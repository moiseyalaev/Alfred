package main

import (
	"log"
	"net"
	"net/http"
	"os"

	"github.com/moiseyalaev/ha-bridge/api"
	"github.com/moiseyalaev/ha-bridge/ha"
)

func main() {
	haURL := os.Getenv("HA_URL")
	haToken := os.Getenv("HA_TOKEN")
	if haToken == "" {
		log.Fatal("HA_TOKEN is not set")
	}
	host := os.Getenv("BRIDGE_HOST")
	if host == "" {
		host = "127.0.0.1" // only this machine; the Docker image overrides it
	}
	port := os.Getenv("BRIDGE_PORT")
	if port == "" {
		port = "8080"
	}

	registryCache := ha.NewRegistryCache()
	registryClient := ha.NewRegistryClient(haURL, haToken, registryCache)
	go registryClient.Run()

	cache := ha.NewCache()
	client := ha.NewClient(haURL, haToken, cache)
	client.UseSupervisor(os.Getenv("SUPERVISOR_URL")) // only set when running on Home Assistant itself

	go client.Run() // persistent WS connection + cache refresh

	h := api.NewHandler(cache, registryCache, client)
	mux := http.NewServeMux()
	mux.HandleFunc("/health", h.Health)
	mux.HandleFunc("/version", h.Version)
	mux.HandleFunc("/home", h.Home)
	mux.HandleFunc("/users", h.Users)
	mux.HandleFunc("/entities", h.Entities)
	mux.HandleFunc("/entities/", h.EntityByID)
	mux.HandleFunc("/resolve/", h.Resolve)
	mux.HandleFunc("/history", h.History)
	mux.HandleFunc("/services", h.CallService)
	mux.HandleFunc("/check", h.Check)
	mux.HandleFunc("/templates", h.Templates)
	mux.HandleFunc("/action-calls", h.ActionCalls)
	mux.HandleFunc("/understand", h.Understand)
	mux.HandleFunc("/assist/questions", h.AssistQuestions)
	mux.HandleFunc("/assist/answers", h.AssistAnswer)
	mux.HandleFunc("/logbook", h.Logbook)
	mux.HandleFunc("/traces", h.Traces)
	mux.HandleFunc("/connections", h.Connections)
	mux.HandleFunc("/errors", h.Errors)
	mux.HandleFunc("/logs", h.Log)
	mux.HandleFunc("/repairs", h.Repair)
	mux.HandleFunc("/registry", h.Registry)
	mux.HandleFunc("/notify", h.Notify)
	mux.HandleFunc("/speech", h.Speech)
	mux.HandleFunc("/setup", h.StartSetup)
	mux.HandleFunc("/setup/", h.Setup)
	mux.HandleFunc("/setup-handlers", h.SetupHandlers)
	mux.HandleFunc("/translations", h.Translations)
	mux.HandleFunc("/apps", h.Apps)
	mux.HandleFunc("/automations", h.WriteAutomation)
	mux.HandleFunc("/automations/list", h.ListAutomations)
	mux.HandleFunc("/automations/", h.AutomationByID)
	mux.HandleFunc("/scripts", h.WriteScript)
	mux.HandleFunc("/scripts/list", h.ListScripts)
	mux.HandleFunc("/scripts/", h.ScriptByID)
	mux.HandleFunc("/scenes", h.WriteScene)
	mux.HandleFunc("/scenes/list", h.ListScenes)
	mux.HandleFunc("/scenes/", h.SceneByID)

	addr := net.JoinHostPort(host, port)
	log.Printf("ha-bridge listening on %s", addr)
	log.Fatal(http.ListenAndServe(addr, api.RequireKey(api.Key(haToken), mux)))
}
