package main

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"image"
	"image/jpeg"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gorilla/websocket"
)

func TestOrgan(t *testing.T) {
	var raw bytes.Buffer
	if err := jpeg.Encode(&raw, image.NewGray(image.Rect(0, 0, 8, 8)), nil); err != nil {
		t.Fatal(err)
	}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		handler := websocket.Upgrader{}
		conn, err := handler.Upgrade(w, r, nil)
		if err != nil {
			t.Error(err)
			return
		}
		defer conn.Close()
		_ = conn.WriteJSON(map[string]any{"data": map[string]any{
			"image": base64.StdEncoding.EncodeToString(raw.Bytes()), "boxes": []any{},
		}})
	}))
	defer upstream.Close()
	s := &service{cfg: config{Token: "test", OrganID: "recamera", HardwareID: "unit-1", Model: "test",
		Preview: "ws" + strings.TrimPrefix(upstream.URL, "http")}, boot: "boot-1", captureSlot: make(chan struct{}, 1)}
	run := func(method, path, body string, authorized bool) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, path, strings.NewReader(body))
		if authorized {
			req.Header.Set("Authorization", "Bearer test")
		}
		out := httptest.NewRecorder()
		s.ServeHTTP(out, req)
		return out
	}
	const challenge = "abcd0000000000000000000000000000"
	var receipt map[string]any
	out := run("GET", "/v1/probe?challenge="+challenge, "", true)
	if out.Code != 200 || json.Unmarshal(out.Body.Bytes(), &receipt) != nil ||
		receipt["challenge"] != challenge || receipt["hardware_id"] != "unit-1" {
		t.Fatalf("probe: %d %s", out.Code, out.Body)
	}
	if out := run("GET", "/snapshot", "", false); out.Code != 401 {
		t.Fatal(out.Code)
	}
	if out := run("GET", "/snapshot", "", true); out.Code != 200 ||
		!bytes.Equal(out.Body.Bytes(), raw.Bytes()) {
		t.Fatal(out.Code)
	}
	if out := run("POST", "/v1/invoke", `{"request_id":"r1","capability":"vision.observe@1","arguments":{}}`, true); out.Code != 200 || !strings.Contains(out.Body.String(), `"request_id":"r1"`) {
		t.Fatal(out.Code, out.Body)
	}
	upstream.Close()
	if out := run("GET", "/health", "", true); out.Code != 503 {
		t.Fatal(out.Code)
	}
	if out := run("GET", "/v1/probe?challenge="+challenge, "", true); out.Code != 200 {
		t.Fatal(out.Code)
	}
}

func TestAVContract(t *testing.T) {
	if _, err := exec.LookPath("python3"); err != nil {
		t.Skip("requires Python 3")
	}
	worker := filepath.Join(t.TempDir(), "worker.py")
	script := `import json,sys
r=json.load(sys.stdin)
op=r["operation"]
a=r["arguments"]
result={"probe":{"light":True,"play":True,"record":True},
        "light":{"brightness":1},
        "play":{"played_ms":500},
        "record":{"wav_base64":"AA==","duration_ms":250,"sample_rate":16000,"channels":1,"mime_type":"audio/wav"}}
print(json.dumps({"output":result[op]}))
`
	if err := os.WriteFile(worker, []byte(script), 0600); err != nil {
		t.Fatal(err)
	}
	s := &service{cfg: config{Token: "test"}, avWorker: worker, captureSlot: make(chan struct{}, 1)}
	for _, name := range []string{"light.set@1", "audio.play@1", "audio.record@1"} {
		req := httptest.NewRequest("POST", "/v1/invoke", strings.NewReader(
			`{"request_id":"case1","capability":"`+name+`","arguments":{}}`))
		req.Header.Set("Authorization", "Bearer test")
		out := httptest.NewRecorder()
		s.ServeHTTP(out, req)
		if out.Code != 200 || !strings.Contains(out.Body.String(), `"request_id":"case1"`) {
			t.Fatal(name, out.Code, out.Body)
		}
	}
}
