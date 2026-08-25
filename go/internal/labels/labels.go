// Package labels hides real model and technique names from non-admin users.
//
// A port of backend/auth/labels.py, and the single place that decides what a
// regular user is allowed to see. The masking happens on the server, before
// anything is serialised, so the real names never reach a non-admin client at
// all — not in the response body, not in DevTools, not in a saved HAR. Doing it
// in the browser instead would be decoration, not a control.
//
// The wording is deliberately generic and is expected to change; it is kept
// byte-identical to the Python map so a response is the same whichever stack
// answered it during the cutover.
package labels

import (
	"sort"
	"strings"
)

// label pairs a real name with what a regular user sees instead.
//
// A slice rather than a map because the replacement is *sequential* and its
// order is load-bearing: Python sorts the keys longest-first (a stable sort, so
// same-length keys keep the dict's insertion order) and applies them in turn,
// which is what stops "CLIP" from clobbering "CLIP ViT-B/32". Go randomises map
// iteration, so the order has to be written down.
type label struct{ real, shown string }

// labelsInPythonOrder mirrors LABELS in backend/auth/labels.py, in its literal
// order. Keep the two in step: a name missing here is a name that leaks.
var labelsInPythonOrder = []label{
	// Detection / vision models
	{"yolov8n", "Modelo A"},
	{"yolov8s", "Modelo A"},
	{"yolov8m", "Modelo A"},
	{"YOLOv8n", "Modelo A"},
	{"YOLOv8s", "Modelo A"},
	{"YOLOv8m", "Modelo A"},
	{"YOLOv8", "Modelo A"},
	{"YOLO", "Modelo A"},
	{"yolo", "Modelo A"},
	// Vision-language
	{"ViT-B/32", "Modelo B"},
	{"ViT-B-16", "Modelo B"},
	{"vit_b_16", "Modelo B"},
	{"RN50", "Modelo B"},
	{"CLIP RN50", "Modelo B"},
	{"CLIP ViT-B/32", "Modelo B"},
	{"CLIP", "Modelo B"},
	{"clip", "Modelo B"},
	// Image classifiers
	{"resnet50", "Modelo C"},
	{"ResNet50", "Modelo C"},
	{"ResNet18", "Modelo C"},
	{"efficientnet_b0", "Modelo C"},
	{"EfficientNet-B0", "Modelo C"},
	{"densenet121", "Modelo C"},
	{"DenseNet121", "Modelo C"},
	{"MobileNetV2", "Modelo C"},
	{"MobileNetV3", "Modelo C"},
	// Face recognition
	{"ArcFace", "Modelo D"},
	{"CosFace", "Modelo D"},
	{"AdaFace", "Modelo D"},
	{"ResNet34", "Modelo D"},
	// OCR / text
	{"DBNet", "Modelo E"},
	{"EAST", "Modelo E"},
	{"CRNN", "Modelo E"},
	// Audio / speech
	{"Whisper", "Modelo F"},
	{"whisper", "Modelo F"},
	{"Speech-to-Text", "Reconhecimento de Fala"},
	// Attack methods / techniques
	{"PGD", "Método 1"},
	{"pgd", "Método 1"},
	{"FGSM", "Método 2"},
	{"fgsm", "Método 2"},
	{"UAP", "Método 3"},
	{"uap", "Método 3"},
}

// sortedLabels is labelsInPythonOrder sorted longest-real-name-first, so a
// multi-word name is replaced before the shorter names inside it.
var sortedLabels = func() []label {
	out := make([]label, len(labelsInPythonOrder))
	copy(out, labelsInPythonOrder)
	// Stable, like Python's sorted(): same-length names keep their literal
	// order, which is what makes the two implementations agree.
	sort.SliceStable(out, func(i, j int) bool {
		return len(out[i].real) > len(out[j].real)
	})
	return out
}()

// genericStage maps a progress percentage to wording that says nothing about
// how the work is actually done. Thresholds descend; the first one the
// percentage reaches wins, exactly as Python's generator expression does.
var genericStages = []struct {
	threshold int
	label     string
}{
	{90, "Finalizando o vídeo"},
	{70, "Blindando o vídeo contra análise"},
	{55, "Removendo informações sensíveis"},
	{40, "Inserindo elementos de proteção"},
	{25, "Criando informações de proteção"},
	{10, "Limpando o vídeo"},
	{0, "Preparando o vídeo"},
}

// MaskString replaces every real name appearing anywhere in the text.
//
// Substring replacement, not whole-word: the names turn up inside sentences
// ("Executando PGD contra YOLOv8n"), and matching only whole tokens would let
// most of them through.
func MaskString(text string) string {
	if text == "" {
		return text
	}
	for _, entry := range sortedLabels {
		if strings.Contains(text, entry.real) {
			text = strings.ReplaceAll(text, entry.real, entry.shown)
		}
	}
	return text
}

// Sanitize walks a decoded JSON structure and masks it, unless the viewer is an
// admin, who gets the real values untouched.
//
// Object *keys* are masked too: result payloads are routinely keyed by model
// name, so masking only the values would publish the whole list of models in
// the key set.
func Sanitize(value any, isAdmin bool) any {
	if isAdmin {
		return value
	}
	return sanitize(value)
}

func sanitize(value any) any {
	switch typed := value.(type) {
	case string:
		return MaskString(typed)
	case map[string]any:
		out := make(map[string]any, len(typed))
		for key, item := range typed {
			out[MaskString(key)] = sanitize(item)
		}
		return out
	case []any:
		out := make([]any, len(typed))
		for i, item := range typed {
			out[i] = sanitize(item)
		}
		return out
	default:
		// Numbers, booleans and null carry no names. json.Number lands here
		// too — it is a distinct named type, not a string, so a type switch
		// does not mistake it for text to be masked, and it re-encodes as the
		// exact literal that was stored.
		return value
	}
}

// Progress returns the stage and message to show for a job.
//
// Admins see the real pipeline stage. Everyone else gets wording derived from
// the percentage alone, so the sequence of steps — which is itself a
// description of the technique — stays on the server.
func Progress(percent int, stage, message string, isAdmin bool) (string, string) {
	if isAdmin {
		return stage, message
	}
	bounded := max(0, min(100, percent))
	for _, entry := range genericStages {
		if bounded >= entry.threshold {
			// Python returns the same text for both fields.
			return entry.label, entry.label
		}
	}
	// Unreachable: the table ends at zero and bounded is never negative.
	return genericStages[len(genericStages)-1].label, genericStages[len(genericStages)-1].label
}

// PublicErrorMessages mirrors PUBLIC_ERROR_MESSAGES in backend/auth/labels.py.
//
// A failure reason is written by the pipeline for an operator, and a real one
// reads `model_artifact_missing:yolov8n.pt`. Masking the names inside it is not
// enough: the *shape* of the reason is itself informative, and the set of
// reasons a system emits is a map of how it works. So a regular user is given a
// message from this table, or a generic one — never the text.
//
// Keep in step with the Python map. A reason missing here is not a leak, it is
// a user told "could not complete" where a specific sentence existed.
var PublicErrorMessages = map[string]string{
	"content_policy_blocked":        "Processamento bloqueado por conteúdo sensível.",
	"content_screening_unavailable": "A verificação de segurança está temporariamente indisponível.",
	"output_validation_failed":      "Não foi possível validar o vídeo processado.",
	"insufficient_local_capability": "Este computador não atende aos requisitos deste processamento.",
}

// genericFailure is what a regular user sees for any reason not in the table.
const genericFailure = "Não foi possível concluir o processamento."

// ErrorForUser ports backend/auth/labels.py::error_for_user.
//
// An admin gets the diagnostic verbatim, because that is the whole point of
// being an admin here. Everyone else gets a fixed sentence.
func ErrorForUser(reason string, isAdmin bool) string {
	if isAdmin {
		return reason
	}
	if public, ok := PublicErrorMessages[reason]; ok {
		return public
	}
	return genericFailure
}
