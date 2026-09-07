// Package execpolicy decides whether a job runs locally or in the cloud.
//
// A port of backend/core/execution_policy.py::recommend_route, narrowed to the
// only report the control plane ever supplies: the web one from
// routes_runtime.py::_web_report(), which declares no CPU, no memory, no
// accelerator and no models. Against that report every module's local profile
// fails, so the decision is a function of the module and the requested route
// alone — but the *reasons* are user-facing Portuguese that has to match
// exactly, so they are pinned by vectors emitted from Python rather than
// rewritten here.
//
// A desktop client evaluates the same policy against its own hardware; that
// path stays in Python, where the capability probe lives.
package execpolicy

import (
	"errors"
	"fmt"
)

// PolicyVersion is recorded on every job's config, so a decision can be
// explained after the policy has moved on. Tracks POLICY_VERSION.
const PolicyVersion = 1

var (
	// ErrUnknownModule and ErrUnknownRoute mirror the ValueErrors
	// recommend_route raises.
	ErrUnknownModule = errors.New("execpolicy: unknown_module")
	ErrUnknownRoute  = errors.New("execpolicy: unknown_execution_route")

	// ErrUnavailable is the 409 the route answers when the caller insisted on
	// local execution: the web tier cannot run a pipeline, only dispatch it.
	ErrUnavailable = errors.New("execpolicy: module cannot run on this computer")
)

// Decision is what recommend_route returns, and what
// routes_process.py::apply_execution_decision copies onto the job config.
type Decision struct {
	PolicyVersion  int      `json:"policy_version"`
	RequestedRoute string   `json:"requested_route"`
	SelectedRoute  string   `json:"selected_route"`
	LocalSupported bool     `json:"local_supported"`
	Reasons        []string `json:"reasons"`
}

// profile is the subset of a module's local requirements that produces a
// reason. Only the thresholds appear, because against the web report every
// check fails and the reason is all that is left.
type profile struct {
	memoryGiB int
	diskGiB   int
	// needsFFmpeg and accelerator report whether those reasons apply.
	needsFFmpeg      bool
	needsAccelerator bool
	vramGiB          int
	needsModels      bool
}

// profiles mirrors _PROFILES. Kept in the same order the reasons are appended.
var profiles = map[string]profile{
	"hide_image_1": {memoryGiB: 2, diskGiB: 1},
	"hide_image_2": {memoryGiB: 2, diskGiB: 1},
	"hide_video_2": {memoryGiB: 4, diskGiB: 2, needsFFmpeg: true},
	"hide_video_1": {memoryGiB: 16, diskGiB: 8, needsAccelerator: true, vramGiB: 6, needsModels: true},
	"hide_video_3": {memoryGiB: 16, diskGiB: 8, needsAccelerator: true, vramGiB: 8, needsModels: true},
	"hide_video_4": {memoryGiB: 8, diskGiB: 4, needsAccelerator: true, vramGiB: 4, needsModels: true},
	// HV5 is the only module that needs both an accelerator and ffmpeg; without
	// this entry Resolve returns ErrUnknownModule and /api/process answers 500
	// to every HV5 request.
	"hide_video_5": {memoryGiB: 16, diskGiB: 8, needsFFmpeg: true, needsAccelerator: true, vramGiB: 8, needsModels: true},
}

// KnownModule reports whether a module has a routing profile.
func KnownModule(moduleID string) bool {
	_, ok := profiles[moduleID]
	return ok
}

// Resolve returns the routing decision for a web request.
//
// Equivalent to recommend_route(module, _web_report(), requested) followed by
// routes_runtime.py::resolve_execution_route's handling — minus the
// desktop-only degradation branch, which needs a desktop runtime and so cannot
// apply here.
func Resolve(moduleID, requested string) (Decision, error) {
	spec, ok := profiles[moduleID]
	if !ok {
		return Decision{}, ErrUnknownModule
	}
	switch requested {
	case "auto", "local", "cloud":
	default:
		return Decision{}, ErrUnknownRoute
	}

	// Every reason the web report triggers, in the order the policy appends
	// them. local_supported is false from the first line onward: a browser is
	// not a place to run a GPU pipeline.
	reasons := []string{"O processamento nativo requer o aplicativo HideVideo Desktop."}
	reasons = append(reasons, fmt.Sprintf("Memória local abaixo de %d GiB.", spec.memoryGiB))
	reasons = append(reasons, fmt.Sprintf("Espaço temporário abaixo de %d GiB.", spec.diskGiB))
	if spec.needsFFmpeg {
		reasons = append(reasons, "FFmpeg local não está disponível.")
	}
	if spec.needsAccelerator {
		reasons = append(reasons, "Acelerador compatível não foi detectado.")
		reasons = append(reasons, fmt.Sprintf("VRAM local abaixo de %d GiB.", spec.vramGiB))
	}
	if spec.needsModels {
		reasons = append(reasons, "Modelos locais necessários ainda não estão instalados.")
	}

	decision := Decision{
		PolicyVersion:  PolicyVersion,
		RequestedRoute: requested,
		LocalSupported: false,
		Reasons:        reasons,
	}

	switch requested {
	case "cloud":
		// An explicit choice replaces the explanation entirely.
		decision.SelectedRoute = "cloud"
		decision.Reasons = []string{"Nuvem selecionada pelo usuário."}
	case "local":
		// Insisting on local against a machine that cannot do it is a refusal,
		// not a silent fallback — the caller asked for something specific.
		decision.SelectedRoute = "unavailable"
	default:
		decision.SelectedRoute = "cloud"
	}
	return decision, nil
}
