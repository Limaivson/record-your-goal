package vpnbridge

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"

	"tailscale.com/tsnet"
)

type Status struct {
	Connected  bool   `json:"connected"`
	State      string `json:"state"`
	TailscaleIP string `json:"tailscale_ip,omitempty"`
	AuthURL    string `json:"auth_url,omitempty"`
	Error      string `json:"error,omitempty"`
	ListenAddr string `json:"listen_addr,omitempty"`
	TargetURL  string `json:"target_url,omitempty"`
}

var (
	mu         sync.Mutex
	tsServer   *tsnet.Server
	httpServer *http.Server
	curStatus  = Status{State: "disconnected"}
)

func setStatus(fn func(*Status)) {
	mu.Lock()
	defer mu.Unlock()
	fn(&curStatus)
}

func GetStatusJSON() string {
	mu.Lock()
	defer mu.Unlock()
	b, _ := json.Marshal(curStatus)
	return string(b)
}

// StartBridge inicia um nó Tailscale em userspace (tsnet) e expõe um proxy HTTP/WebSocket local
// encaminhando tráfego criptografado pela VPN até o backend na Raspberry Pi.
func StartBridge(stateDir, hostname, authKey, targetURL, listenAddr string) error {
	StopBridge()

	if hostname == "" {
		hostname = "record-your-goal-app"
	}
	if listenAddr == "" {
		listenAddr = "127.0.0.1:18000"
	}
	if stateDir != "" {
		_ = os.MkdirAll(stateDir, 0700)
	}

	parsedTarget, err := url.Parse(targetURL)
	if err != nil {
		setStatus(func(s *Status) {
			s.Connected = false
			s.State = "error"
			s.Error = fmt.Sprintf("URL de destino inválida: %v", err)
		})
		return err
	}

	setStatus(func(s *Status) {
		s.Connected = false
		s.State = "connecting"
		s.Error = ""
		s.AuthURL = ""
		s.ListenAddr = listenAddr
		s.TargetURL = targetURL
	})

	srv := &tsnet.Server{
		Hostname: hostname,
		Dir:      stateDir,
		AuthKey:  authKey,
	}

	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()

	// Monitora AuthURL caso não tenha AuthKey
	go func() {
		lc, err := srv.LocalClient()
		if err != nil {
			return
		}
		for i := 0; i < 45; i++ {
			st, err := lc.Status(context.Background())
			if err == nil && st != nil {
				if st.AuthURL != "" {
					setStatus(func(s *Status) {
						s.AuthURL = st.AuthURL
						s.State = "needs_login"
					})
				}
				if st.BackendState == "Running" && len(st.TailscaleIPs) > 0 {
					setStatus(func(s *Status) {
						s.Connected = true
						s.State = "connected"
						s.TailscaleIP = st.TailscaleIPs[0].String()
						s.AuthURL = ""
					})
					return
				}
			}
			time.Sleep(1 * time.Second)
		}
	}()

	tsStatus, err := srv.Up(ctx)
	if err != nil {
		_ = srv.Close()
		setStatus(func(s *Status) {
			s.Connected = false
			s.State = "error"
			s.Error = err.Error()
		})
		return err
	}

	var tsIP string
	if len(tsStatus.TailscaleIPs) > 0 {
		tsIP = tsStatus.TailscaleIPs[0].String()
	}

	setStatus(func(s *Status) {
		s.Connected = true
		s.State = "connected"
		s.TailscaleIP = tsIP
		s.AuthURL = ""
		s.Error = ""
	})

	tsHTTPClient := srv.HTTPClient()
	proxy := httputil.NewSingleHostReverseProxy(parsedTarget)
	proxy.Transport = tsHTTPClient.Transport

	mux := http.NewServeMux()
	mux.HandleFunc("/__vpn_status", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(GetStatusJSON()))
	})

	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		// Suporte a WebSocket (/ws) tunelado pelo tsnet.Dial
		if strings.EqualFold(r.Header.Get("Upgrade"), "websocket") {
			handleWebSocketTunnel(w, r, srv, parsedTarget)
			return
		}
		proxy.ServeHTTP(w, r)
	})

	hs := &http.Server{
		Addr:    listenAddr,
		Handler: mux,
	}

	mu.Lock()
	tsServer = srv
	httpServer = hs
	mu.Unlock()

	go func() {
		if err := hs.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			setStatus(func(s *Status) {
				s.Connected = false
				s.State = "error"
				s.Error = err.Error()
			})
		}
	}()

	return nil
}

func handleWebSocketTunnel(w http.ResponseWriter, r *http.Request, srv *tsnet.Server, target *url.URL) {
	host := target.Host
	if !strings.Contains(host, ":") {
		host += ":80"
	}

	upstream, err := srv.Dial(r.Context(), "tcp", host)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	defer upstream.Close()

	hj, ok := w.(http.Hijacker)
	if !ok {
		http.Error(w, "Hijacking unsupported", http.StatusInternalServerError)
		return
	}
	clientConn, buf, err := hj.Hijack()
	if err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}
	defer clientConn.Close()

	r.Host = target.Host
	if err := r.Write(upstream); err != nil {
		return
	}
	if buf.Reader.Buffered() > 0 {
		pending := make([]byte, buf.Reader.Buffered())
		_, _ = buf.Read(pending)
		_, _ = upstream.Write(pending)
	}

	errCh := make(chan error, 2)
	go func() {
		_, e := io.Copy(upstream, clientConn)
		errCh <- e
	}()
	go func() {
		_, e := io.Copy(clientConn, upstream)
		errCh <- e
	}()
	<-errCh
}

func StopBridge() {
	mu.Lock()
	hs := httpServer
	srv := tsServer
	httpServer = nil
	tsServer = nil
	mu.Unlock()

	if hs != nil {
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
		_ = hs.Shutdown(ctx)
		cancel()
	}
	if srv != nil {
		_ = srv.Close()
	}
	setStatus(func(s *Status) {
		s.Connected = false
		s.State = "disconnected"
		s.TailscaleIP = ""
	})
}

func IsPortOpen(addr string) bool {
	c, err := net.DialTimeout("tcp", addr, 300*time.Millisecond)
	if err != nil {
		return false
	}
	_ = c.Close()
	return true
}
