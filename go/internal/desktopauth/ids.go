package desktopauth

import "github.com/DairoJunior/hidevideo/go/internal/ids"

// Indirected so tests can make id generation deterministic without reaching
// into the ids package, which is shared.
var idsNew = ids.New
