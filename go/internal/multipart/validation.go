package multipart

import (
	"context"
	"fmt"

	"github.com/DairoJunior/hidevideo/go/internal/dispatch"
	"github.com/DairoJunior/hidevideo/go/internal/uploads"
)

// WorkerValidator asks the validation queue to inspect an assembled upload.
//
// The same task queue that runs the image and LSB modules: validation is a
// download and a probe, so it wants CPU and no weights. It travels as its own
// task rather than as part of the job, because an upload has to be validated
// before anything is allowed to process it.
type WorkerValidator struct {
	dispatcher dispatch.ValidationDispatcher
}

func NewWorkerValidator(dispatcher dispatch.ValidationDispatcher) *WorkerValidator {
	return &WorkerValidator{dispatcher: dispatcher}
}

// Validate dispatches the verdict request.
//
// The payload maps onto validate_upload's keyword arguments in
// engine/runpod_handler.py. It carries no config and no owner: the worker only needs
// to find the object, know what it claims to be, and say whether it is.
func (v *WorkerValidator) Validate(ctx context.Context, upload uploads.Record) error {
	if upload.ObjectKey == "" {
		return fmt.Errorf("multipart: upload %s has no object to validate", upload.UploadID)
	}
	_, err := v.dispatcher.DispatchValidation(ctx, dispatch.ValidationTask{
		UploadID:     upload.UploadID,
		ObjectKey:    upload.ObjectKey,
		Kind:         upload.Kind,
		ExpectedSize: upload.ExpectedSize,
	})
	return err
}
