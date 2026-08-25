package jobconfig

// fields is the ProcessRequest contract, one entry per parameter the route
// accepts. Written out rather than inferred from a struct because the bounds
// are the point: several of them decide how long a job occupies a GPU billed
// by the second, and they are checked against the pydantic model field by
// field in the test alongside this file.
//
// Order matches backend/api/routes_process.py, so the two read the same way.
var fields = []field{
	{name: "video_id", kind: kindString, required: true},
	{name: "hide_mode", kind: kindString, def: "hide_video_1", pattern: "^(hide_video_[1-5]|hide_image_[12])$"},
	{name: "execution_route", kind: kindString, def: "auto", pattern: "^(auto|local|cloud)$"},
	{name: "target_model", kind: kindString, def: "both", pattern: "^(yolo|clip|both)$"},
	{name: "method", kind: kindString, def: "pgd", pattern: "^(fgsm|pgd)$"},
	{name: "quality", kind: kindString, def: "standard", pattern: "^(preview|fast|standard|high|vps_cpu)$"},
	{name: "eps", kind: kindFloat, def: 0.01568627450980392, min: ptr(0), max: ptr(0.12549019607843137)},
	{name: "yolo_mode", kind: kindString, def: "suppress", pattern: "^(suppress|misclassify)$"},
	{name: "yolo_target_class", kind: kindOptInt, def: nil},
	{name: "clip_target_text", kind: kindString, def: "an empty room"},
	{name: "clip_original_text", kind: kindOptString, def: nil},
	{name: "lambda_yolo", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "lambda_clip", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "batch_size", kind: kindInt, def: 8, min: ptr(1), max: ptr(64)},
	{name: "uap_mode", kind: kindBool, def: false},
	{name: "uap_sample_size", kind: kindInt, def: 15, min: ptr(5), max: ptr(50)},
	{name: "uap_epochs", kind: kindInt, def: 5, min: ptr(1), max: ptr(20)},
	{name: "ensemble_enabled", kind: kindBool, def: false},
	{name: "ensemble_models", kind: kindStringList, def: []string{"yolov8n", "ViT-B/32", "resnet50"}},
	{name: "audio_perturb", kind: kindBool, def: false},
	{name: "audio_intensity", kind: kindFloat, def: 0.5, min: ptr(0.1), max: ptr(1.0)},
	{name: "audio_mode", kind: kindString, def: "combined"},
	{name: "visual_noise_enabled", kind: kindBool, def: false},
	{name: "visual_noise_type", kind: kindString, def: "gaussian", pattern: "^(gaussian|uniform|salt_pepper)$"},
	{name: "visual_noise_intensity", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "compression_robust", kind: kindBool, def: false},
	{name: "hash_attack", kind: kindBool, def: false},
	{name: "lambda_hash", kind: kindFloat, def: 0.3, min: ptr(0), max: ptr(1)},
	{name: "embedding_diversity", kind: kindBool, def: false},
	{name: "lambda_diversity", kind: kindFloat, def: 0.3, min: ptr(0), max: ptr(1)},
	{name: "nsfw_attack", kind: kindBool, def: false},
	{name: "lambda_nsfw", kind: kindFloat, def: 0.4, min: ptr(0), max: ptr(1)},
	{name: "nsfw_feature_weight", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "ocr_attack", kind: kindBool, def: false},
	{name: "lambda_ocr", kind: kindFloat, def: 0.3, min: ptr(0), max: ptr(1)},
	{name: "ocr_feature_weight", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "face_attack", kind: kindBool, def: false},
	{name: "lambda_face", kind: kindFloat, def: 0.3, min: ptr(0), max: ptr(1)},
	{name: "face_feature_weight", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "face_mode", kind: kindString, def: "disrupt", pattern: "^(disrupt|impersonate)$"},
	{name: "face_reference_id", kind: kindOptString, def: nil},
	{name: "face_ensemble", kind: kindBool, def: false},
	{name: "face_freq_attack", kind: kindBool, def: false},
	{name: "face_makeup_attack", kind: kindBool, def: false},
	{name: "lsb_mode", kind: kindString, def: "cloak", pattern: "^(cloak|embed)$"},
	{name: "lsb_intensity", kind: kindFloat, def: 0.8, min: ptr(0), max: ptr(1)},
	{name: "lsb_affect_bits", kind: kindInt, def: 1, min: ptr(1), max: ptr(3)},
	{name: "metadata_clean", kind: kindBool, def: true},
	{name: "metadata_mode", kind: kindString, def: "strip", pattern: "^(strip|spoof)$"},
	{name: "hv4_target_text", kind: kindString, def: ""},
	{name: "hv4_language", kind: kindString, def: "pt", pattern: "^[a-z]{2}$"},
	{name: "hv4_model", kind: kindString, def: "tiny", pattern: "^(tiny|base|small)$"},
	{name: "hv4_epsilon", kind: kindFloat, def: 0.01, min: ptr(0.003), max: ptr(0.05)},
	{name: "hv4_steps", kind: kindInt, def: 150, min: ptr(20), max: ptr(500)},

	// HV5's parameters, from routes_process.py. They are deliberately its own
	// contract rather than the shared audio/visual-noise fields: the module
	// evolves without disturbing HV1-HV4, which is why the names repeat what
	// look like existing ones.
	{name: "hv5_diversity_intensity", kind: kindFloat, def: 0.3, min: ptr(0), max: ptr(0.6)},
	{name: "hv5_compression_robust", kind: kindBool, def: true},
	{name: "hv5_compression_quality_min", kind: kindInt, def: 65, min: ptr(40), max: ptr(95)},
	{name: "hv5_compression_quality_max", kind: kindInt, def: 90, min: ptr(40), max: ptr(95)},
	{name: "hv5_ensemble_enabled", kind: kindBool, def: true},
	{name: "hv5_ensemble_profile", kind: kindString, def: "balanced", pattern: "^(light|balanced)$"},
	{name: "hv5_visual_noise_enabled", kind: kindBool, def: false},
	{name: "hv5_visual_noise_type", kind: kindString, def: "gaussian", pattern: "^(gaussian|uniform|salt_pepper)$"},
	{name: "hv5_visual_noise_intensity", kind: kindFloat, def: 0.5, min: ptr(0), max: ptr(1)},
	{name: "hv5_audio_perturb", kind: kindBool, def: false},
	{name: "hv5_audio_mode", kind: kindString, def: "combined"},
	{name: "hv5_audio_intensity", kind: kindFloat, def: 0.5, min: ptr(0.1), max: ptr(1)},
}
