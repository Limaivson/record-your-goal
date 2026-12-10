package main

import (
	"flag"
	"fmt"
	"os"
	"os/signal"
	"syscall"
	"time"

	vpnbridge "recordyourgoal/vpn_bridge"
)

func main() {
	stateDir := flag.String("state-dir", "./ts_state", "Diretório de estado do Tailscale")
	hostname := flag.String("hostname", "record-your-goal-desktop", "Nome do dispositivo na Tailnet")
	authKey := flag.String("auth-key", os.Getenv("TS_AUTHKEY"), "Tailscale Auth Key (opcional)")
	target := flag.String("target", "", "URL do backend na Raspberry Pi (ex: http://100.64.0.10:8000)")
	listen := flag.String("listen", "127.0.0.1:18000", "Endereço local do proxy")
	flag.Parse()

	if *target == "" {
		fmt.Fprintln(os.Stderr, "Erro: --target é obrigatório")
		os.Exit(1)
	}

	go func() {
		for {
			fmt.Println("STATUS:" + vpnbridge.GetStatusJSON())
			time.Sleep(1500 * time.Millisecond)
		}
	}()

	if err := vpnbridge.StartBridge(*stateDir, *hostname, *authKey, *target, *listen); err != nil {
		fmt.Fprintln(os.Stderr, "Erro:", err)
		os.Exit(1)
	}

	fmt.Println("STATUS:" + vpnbridge.GetStatusJSON())

	sigCh := make(chan os.Signal, 1)
	signal.Notify(sigCh, syscall.SIGINT, syscall.SIGTERM)
	<-sigCh
	vpnbridge.StopBridge()
}
