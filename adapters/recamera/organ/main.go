package main

import (
	"crypto/subtle"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"

	"github.com/gorilla/websocket"
)

const maxJPEG = 1800000
const version = "0.2.0"
const capability = "vision.observe@1"

var identifier = regexp.MustCompile(`^[A-Za-z0-9_-]{1,64}$`)
var nonce = regexp.MustCompile(`^[a-f0-9]{32}$`)

type config struct {
	Listen, Preview, Token, Cert, Key, HardwareID, OrganID, Model string
}

type service struct {
	cfg         config
	boot        string
	captureSlot chan struct{}
	avWorker    string
}

type frame struct {
	jpeg      []byte
	encoded   string
	inference map[string]json.RawMessage
}

func (s *service) capture() (frame, error) {
	select {
	case s.captureSlot <- struct{}{}:
		defer func() { <-s.captureSlot }()
	default:
		return frame{}, errors.New("busy")
	}
	dialer := websocket.Dialer{HandshakeTimeout: 1500 * time.Millisecond}
	conn, _, err := dialer.Dial(s.cfg.Preview, nil)
	if err != nil {
		return frame{}, err
	}
	defer conn.Close()
	conn.SetReadLimit(2800000)
	conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	_, body, err := conn.ReadMessage()
	if err != nil {
		return frame{}, err
	}
	var payload map[string]json.RawMessage
	if err := json.Unmarshal(body, &payload); err != nil {
		return frame{}, err
	}
	if raw, ok := payload["data"]; ok {
		if err := json.Unmarshal(raw, &payload); err != nil {
			return frame{}, err
		}
	}
	var result frame
	if err := json.Unmarshal(payload["image"], &result.encoded); err != nil || len(result.encoded) > 2400000 {
		return frame{}, errors.New("invalid JPEG payload")
	}
	result.jpeg, err = base64.StdEncoding.Strict().DecodeString(result.encoded)
	if err != nil || len(result.jpeg) < 4 || len(result.jpeg) > maxJPEG ||
		result.jpeg[0] != 0xff || result.jpeg[1] != 0xd8 ||
		result.jpeg[len(result.jpeg)-2] != 0xff || result.jpeg[len(result.jpeg)-1] != 0xd9 {
		return frame{}, errors.New("invalid JPEG")
	}
	if payload["classes"] != nil || payload["boxes"] != nil || payload["points"] != nil || payload["keypoints"] != nil {
		result.inference = make(map[string]json.RawMessage)
		size := 0
		for _, name := range []string{"count", "resolution", "classes", "labels", "boxes", "points", "keypoints", "perf"} {
			if data := payload[name]; data != nil {
				size += len(data)
				result.inference[name] = data
			}
		}
		if size > 200000 {
			result.inference = nil
		}
	}
	return result, nil
}

func send(w http.ResponseWriter, status int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(data)
}

func (s *service) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte("Bearer "+s.cfg.Token)) != 1 {
		send(w, http.StatusUnauthorized, map[string]string{"code": "unauthorized"})
		return
	}
	path := r.URL.Path
	method := http.MethodGet
	if path == "/v1/invoke" {
		method = http.MethodPost
	}
	if r.Method != method {
		w.Header().Set("Allow", method)
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	if path == "/v1/probe" {
		challenge := r.URL.Query().Get("challenge")
		if !nonce.MatchString(challenge) {
			send(w, 400, map[string]string{"code": "invalid_input"})
			return
		}
		send(w, 200, map[string]any{
			"acknowledged": true, "challenge": challenge, "hardware_id": s.cfg.HardwareID,
			"boot_id": s.boot, "firmware_version": version, "spinal_protocol_version": "1.0.0",
		})
		return
	}
	switch path {
	case "/health", "/snapshot", "/inference", "/v1/describe", "/v1/invoke":
	default:
		w.WriteHeader(http.StatusNotFound)
		return
	}
	var request struct {
		RequestID  string `json:"request_id"`
		Capability string `json:"capability"`
		OrganID    string `json:"organ_id"`
		Arguments  map[string]json.RawMessage
	}
	if path == "/v1/invoke" {
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 225000))
		if decoder.Decode(&request) != nil || decoder.Decode(new(any)) != io.EOF ||
			!identifier.MatchString(request.RequestID) ||
			(request.OrganID != "" && request.OrganID != s.cfg.OrganID) ||
			request.Arguments == nil {
			send(w, 400, map[string]string{"code": "invalid_input"})
			return
		}
		if spec, ok := avSpecs[request.Capability]; ok {
			s.invokeAV(w, r, spec, request.RequestID, request.Arguments)
			return
		}
		if request.Capability != capability || len(request.Arguments) != 0 {
			send(w, 400, map[string]string{"code": "invalid_input"})
			return
		}
	}
	start := time.Now()
	photo, err := s.capture()
	inferenceReady := err == nil && photo.inference != nil
	if path == "/v1/describe" {
		send(w, 200, map[string]any{
			"protocol": "spinal.capabilities.v1", "name": "reCamera", "adapter_version": version,
			"hardware_id": s.cfg.HardwareID, "deployment": "device-local", "capture_available": err == nil,
			"capabilities": append([]any{map[string]any{
				"id": capability, "mode": "sync", "timeout_ms": 5000, "available": inferenceReady, "model": s.cfg.Model,
				"input": map[string]any{"type": "object", "maxProperties": 0},
				"output": map[string]any{"type": "object", "required": []string{"jpeg_base64", "inference"},
					"additionalProperties": false, "properties": map[string]any{
						"jpeg_base64": map[string]any{"type": "string", "minLength": 1, "maxLength": 2400000},
						"inference":   map[string]any{"type": "object"},
					}},
			}}, s.describeAV(r)...),
		})
		return
	}
	if err != nil || ((path == "/inference" || path == "/v1/invoke") && !inferenceReady) {
		code := "offline"
		if err != nil && err.Error() == "busy" {
			code = "busy"
		}
		send(w, 503, map[string]string{"code": code})
		return
	}
	switch path {
	case "/health":
		w.WriteHeader(204)
	case "/snapshot":
		w.Header().Set("Content-Type", "image/jpeg")
		_, _ = w.Write(photo.jpeg)
	case "/inference":
		send(w, 200, photo.inference)
	case "/v1/invoke":
		send(w, 200, map[string]any{"request_id": request.RequestID, "model": s.cfg.Model,
			"elapsed_ms": time.Since(start).Milliseconds(),
			"output":     map[string]any{"jpeg_base64": photo.encoded, "inference": photo.inference}})
	}
}

func main() {
	if len(os.Args) != 2 {
		log.Fatal("usage: recamera-organ config.json")
	}
	data, err := os.ReadFile(os.Args[1])
	if err != nil {
		log.Fatal(err)
	}
	cfg := config{Listen: ":8134", Preview: "ws://127.0.0.1:8090", OrganID: "recamera", Model: "recamera-onboard"}
	if err := json.Unmarshal(data, &cfg); err != nil {
		log.Fatal(err)
	}
	endpoint, err := url.Parse(cfg.Preview)
	if err != nil || endpoint.Scheme != "ws" || endpoint.Hostname() != "127.0.0.1" ||
		endpoint.User != nil || len(cfg.Token) < 32 || !identifier.MatchString(cfg.HardwareID) ||
		!identifier.MatchString(cfg.OrganID) || cfg.Cert == "" || cfg.Key == "" {
		log.Fatal("invalid configuration, check local WebSocket, identity, TLS and token")
	}
	boot, err := os.ReadFile("/proc/sys/kernel/random/boot_id")
	if err != nil {
		log.Fatal(fmt.Errorf("read kernel boot identity: %w", err))
	}
	server := http.Server{Addr: cfg.Listen, ReadHeaderTimeout: 3 * time.Second, ReadTimeout: 5 * time.Second,
		WriteTimeout: 15 * time.Second, IdleTimeout: 15 * time.Second, MaxHeaderBytes: 8192,
		Handler: &service{cfg: cfg, boot: strings.TrimSpace(string(boot)), captureSlot: make(chan struct{}, 1), avWorker: avWorkerPath(os.Args[1])}}
	log.Fatal(server.ListenAndServeTLS(cfg.Cert, cfg.Key))
}
