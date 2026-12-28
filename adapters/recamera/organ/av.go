package main

import (
	"bytes"
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"time"
)

//go:embed av_capabilities.json
var avManifest []byte

type avSpec struct {
	Operation string
	Input     json.RawMessage
	Output    json.RawMessage
}

var avSpecs map[string]avSpec

func init() {
	if err := json.Unmarshal(avManifest, &avSpecs); err != nil {
		panic(err)
	}
}

func (s *service) av(ctx context.Context, op string, args map[string]json.RawMessage) (map[string]any, string) {
	if s.avWorker == "" {
		return nil, "offline"
	}
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	body, err := json.Marshal(map[string]any{"operation": op, "arguments": args})
	if err != nil {
		return nil, "invalid_input"
	}
	cmd := exec.CommandContext(ctx, "python3", "-I", s.avWorker)
	cmd.Stdin = bytes.NewReader(body)
	raw, err := cmd.Output()
	if errors.Is(ctx.Err(), context.DeadlineExceeded) {
		return nil, "timeout"
	}
	if err != nil || len(raw) > 270000 {
		return nil, "offline"
	}
	var reply struct {
		Output map[string]any
		Error  string
	}
	if json.Unmarshal(raw, &reply) != nil {
		return nil, "upstream_error"
	}
	switch reply.Error {
	case "busy", "invalid_input", "upstream_error":
		return nil, reply.Error
	}
	if reply.Output == nil {
		return nil, "upstream_error"
	}
	return reply.Output, ""
}

func (s *service) describeAV(r *http.Request) []any {
	states, _ := s.av(r.Context(), "probe", nil)
	result := make([]any, 0, len(avSpecs))
	for _, name := range []string{"audio.record@1", "audio.play@1", "light.set@1"} {
		spec := avSpecs[name]
		result = append(result, map[string]any{
			"id": name, "mode": "sync", "timeout_ms": 14000,
			"input": spec.Input, "output": spec.Output, "available": states[spec.Operation] == true,
			"model": "recamera-hardware",
		})
	}
	return result
}

func (s *service) invokeAV(w http.ResponseWriter, r *http.Request, spec avSpec, requestID string, args map[string]json.RawMessage) {
	start := time.Now()
	result, code := s.av(r.Context(), spec.Operation, args)
	if code != "" {
		status := http.StatusServiceUnavailable
		if code == "invalid_input" {
			status = http.StatusBadRequest
		}
		send(w, status, map[string]string{"code": code})
		return
	}
	send(w, 200, map[string]any{"request_id": requestID, "model": "recamera-hardware",
		"elapsed_ms": time.Since(start).Milliseconds(), "output": result})
}

func avWorkerPath(configPath string) string {
	path := filepath.Join(filepath.Dir(configPath), "av_worker.py")
	if _, err := os.Stat(path); err == nil {
		return path
	}
	return ""
}
