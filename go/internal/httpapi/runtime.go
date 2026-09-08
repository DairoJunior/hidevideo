package httpapi

import (
	"net/http"
	"unicode/utf8"

	"github.com/DairoJunior/hidevideo/go/internal/execpolicy"
)

// webCapabilityReport is what routes_runtime.py::_web_report() builds: a
// report that declares nothing.
//
// It is a constant rather than a probe because it describes the *client*, and
// from a browser there is nothing to probe — the desktop app measures its own
// machine and sends that instead. Declaring zeros is what makes every module's
// local profile fail, which is the honest answer: a browser cannot run a GPU
// pipeline.
//
// The shape comes from build_capability_report, and the test alongside this
// file compares it field by field against what Python actually emits.
var webCapabilityReport = map[string]any{
	"schema_version":   1,
	"client_type":      "web",
	"cpu_class":        0,
	"memory_class_gib": 0,
	"disk_class_gib":   0,
	"accelerator":      "unknown",
	"vram_class_gib":   0,
	"ffmpeg":           false,
	// Non-nil so both serialise as [] rather than null, which is what the
	// policy's set arithmetic expects on the Python side.
	"encoders": []string{},
	"models":   []string{},
}

func (s *Server) registerRuntimeRoutes(mux *http.ServeMux) {
	mux.Handle("GET /api/runtime/capabilities",
		s.requireUser(http.HandlerFunc(s.handleCapabilities)))
	mux.Handle("POST /api/runtime/recommend",
		s.requireUser(http.HandlerFunc(s.handleRecommend)))
}

// handleCapabilities reports what this client can do.
//
// Always the web report: this process is a server, never a desktop runtime.
// The Python route can answer either way — `is_desktop_runtime()` is true when
// the desktop app supplies its account context, or when the install has no
// distributed workers — and the desktop half stays there, where the probe
// lives.
func (s *Server) handleCapabilities(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, webCapabilityReport)
}

type recommendRequest struct {
	ModuleID       string `json:"module_id"`
	RequestedRoute string `json:"requested_route"`
}

func (s *Server) handleRecommend(w http.ResponseWriter, r *http.Request) {
	// Pydantic defaults requested_route to "auto"; an omitted key must not
	// become an empty, invalid route.
	body := recommendRequest{RequestedRoute: "auto"}
	if !s.decodeAuthBody(w, r, &body) {
		return
	}
	// The model bounds both with a pattern, so a bad value is a 422 before any
	// policy runs — same split as everywhere else.
	if utf8.RuneCountInString(body.ModuleID) == 0 || !execpolicy.KnownModule(body.ModuleID) {
		writeDetail(w, http.StatusUnprocessableEntity,
			"module_id must be one of hide_video_1-4 or hide_image_1-2")
		return
	}
	switch body.RequestedRoute {
	case "auto", "local", "cloud":
	default:
		writeDetail(w, http.StatusUnprocessableEntity,
			"requested_route must be auto, local or cloud")
		return
	}

	decision, err := execpolicy.Resolve(body.ModuleID, body.RequestedRoute)
	if err != nil {
		// Unreachable after the checks above, so this is a wiring bug.
		s.log.Error("routing rejected a request the validation accepted")
		writeDetail(w, http.StatusInternalServerError, "Could not evaluate the route.")
		return
	}

	if decision.SelectedRoute == "unavailable" {
		// The same 409 envelope /api/process uses, because the same client
		// code reads it: frontend/js/execution-routing.js pulls
		// detail.message out of the body.
		writeJSON(w, http.StatusConflict, detailEnvelope{Detail: routeConflict{
			Message:  "Este computador não atende aos requisitos seguros do módulo.",
			Decision: decision,
		}})
		return
	}
	writeJSON(w, http.StatusOK, decision)
}
