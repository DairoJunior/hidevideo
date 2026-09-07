package httpapi

import (
	"net/http"

	"github.com/DairoJunior/hidevideo/go/internal/configschema"
)

func (s *Server) registerConfigSchemaRoutes(mux *http.ServeMux) {
	mux.Handle("GET /api/config-schema",
		s.requireUser(http.HandlerFunc(s.handleConfigSchema)))
}

// handleConfigSchema describes the processing form.
//
// Two filters, and they are different things. The *wording* depends on the
// role, which is what replaces backend/auth/page_filter.py — a regular user is
// told a control protects "objetos" where an admin is told it attacks YOLO.
// The *set of modules* depends on the grants, so the form for a module a user
// cannot run is not sent at all: `/api/process` refuses it anyway (403), and
// offering a form that ends in a refusal is worse than not offering it.
//
// The response differs per role and per grant, so nothing in front of it may
// hold a copy — which withSecurityHeaders already ensures for every route by
// setting `Cache-Control: no-store`. Stated here because it is load-bearing
// for this route specifically: a shared cache serving one user's form to
// another would defeat both filters.
func (s *Server) handleConfigSchema(w http.ResponseWriter, r *http.Request) {
	user := currentUser(r)
	document := configschema.Build(user.IsAdmin())

	granted := make(map[string]bool, len(user.EffectiveModules()))
	for _, module := range user.EffectiveModules() {
		granted[module] = true
	}

	allowed := make([]configschema.Module, 0, len(document.Modules))
	for _, module := range document.Modules {
		if granted[module.ID] {
			allowed = append(allowed, module)
		}
	}
	document.Modules = allowed
	writeJSON(w, http.StatusOK, document)
}
