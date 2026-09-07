package configschema

// The form itself, one entry per module.
//
// Wording follows frontend/index.html, which is the parity source: where that
// file carries an <!--A-->/<!--U--> pair, the two wordings appear here as
// `admin` and `user`. Where it carries a single string, `user` is left empty
// and both roles see the same thing — most of this form is about intensity and
// speed, which needs no hiding.
//
// Only wording is role-dependent. Values are shared, because they are the wire
// contract: both roles send `target_model=yolo`, and only one of them is told
// that is what it is called.
//
// Defaults and ranges are deliberately absent — `Build` reads them from
// jobconfig, which is what the request is validated against.

// Shared groups, because five of the six modules offer the same speed/strength
// controls and repeating them is how they drift apart.
var (
	qualityField = fieldSpec{
		name: "quality", control: ControlChoice,
		label: text{admin: "Velocidade vs. qualidade"},
		hint: text{
			admin: "Preview testa rápido. Standard e High usam GPU e demoram mais.",
			user:  "Mais rápido entrega antes; mais alto entrega melhor.",
		},
		choices: []choiceSpec{
			{"preview", text{admin: "Teste rápido"}},
			{"fast", text{admin: "Rápido"}},
			{"vps_cpu", text{admin: "Normal (CPU)"}},
			{"standard", text{admin: "Alta (GPU)"}},
			{"high", text{admin: "Máxima (GPU)"}},
		},
	}

	methodField = fieldSpec{
		name: "method", control: ControlChoice,
		label: text{admin: "Método"},
		hint: text{
			admin: "PGD itera e é mais preciso; FGSM faz um único passo e é mais rápido.",
			user:  "O método preciso costuma dar melhor resultado, mas demora mais.",
		},
		choices: []choiceSpec{
			{"fgsm", text{admin: "FGSM (rápido)", user: "Rápido"}},
			{"pgd", text{admin: "PGD (preciso)", user: "Preciso"}},
		},
	}

	// The perturbation budget, in the units the engine uses. The slider steps
	// in 1/255 because that is how the limit is reasoned about — "4/255" is
	// the number in the code, the tests and the acceptance runs.
	epsField = fieldSpec{
		name: "eps", control: ControlSlider,
		label: text{admin: "Intensidade"},
		hint: text{
			admin: "Orçamento L∞ da perturbação. 4/255 é sutil; acima de 12/255 pode ficar visível.",
			user:  "Mais intensidade protege mais, e acima de um certo ponto pode ficar visível.",
		},
		step: ptr(1.0 / 255.0),
	}

	targetModelField = fieldSpec{
		name: "target_model", control: ControlChoice,
		label: text{admin: "Modelo alvo", user: "O que proteger"},
		hint: text{
			admin: "YOLO detecta objetos; CLIP classifica o significado. Ambos cobre os dois.",
			user:  "Ambos protege a detecção de objetos e o significado ao mesmo tempo.",
		},
		choices: []choiceSpec{
			{"yolo", text{admin: "YOLO", user: "Objetos"}},
			{"clip", text{admin: "CLIP", user: "Significado"}},
			{"both", text{admin: "Ambos"}},
		},
	}

	clipTargetField = fieldSpec{
		name: "clip_target_text", control: ControlText,
		label: text{
			admin: "Texto alvo do CLIP",
			user:  `O que a análise automática deve "ver"`,
		},
		hint: text{
			admin: "Em inglês. É a classe para a qual o embedding é empurrado.",
			user:  "Descreva em inglês algo inofensivo que o conteúdo poderia ser.",
		},
		placeholder: "a person walking on the beach",
	}

	yoloModeField = fieldSpec{
		name: "yolo_mode", control: ControlChoice,
		label: text{admin: "YOLO — modo", user: "Detecção — modo"},
		hint: text{
			admin: "Suprimir remove as detecções; misclassificar troca a classe prevista.",
			user:  "Suprimir faz os objetos passarem despercebidos; confundir faz o sistema entendê-los como outra coisa.",
		},
		choices: []choiceSpec{
			{"suppress", text{admin: "Suprimir detecções"}},
			{"misclassify", text{admin: "Misclassificar", user: "Confundir"}},
		},
	}

	lambdaYoloField = fieldSpec{
		name: "lambda_yolo", control: ControlSlider,
		label: text{admin: "Peso YOLO", user: "Peso — objetos"},
		step:  ptr(0.05),
	}

	lambdaClipField = fieldSpec{
		name: "lambda_clip", control: ControlSlider,
		label: text{admin: "Peso CLIP", user: "Peso — significado"},
		step:  ptr(0.05),
	}

	batchSizeField = fieldSpec{
		name: "batch_size", control: ControlNumber,
		label: text{admin: "Tamanho do lote"},
		hint: text{
			admin: "Quadros por passagem. Maior é mais rápido e usa mais memória de vídeo.",
			user:  "Valores maiores processam mais rápido e exigem mais do equipamento.",
		},
		step: ptr(1),
	}
)

// The optional attacks, each a toggle that reveals its own weights. Shared
// because four modules offer the same set and they must behave identically.
var (
	hashAttackFields = []fieldSpec{
		{
			name: "hash_attack", control: ControlToggle,
			label: text{admin: "Ataque a hash perceptual", user: "Resistir a busca por similaridade"},
			hint: text{
				admin: "Afasta o pHash/dHash do original, quebrando correspondência por similaridade.",
				user:  "Dificulta que o conteúdo seja encontrado por semelhança com o original.",
			},
		},
		{
			name: "lambda_hash", control: ControlSlider,
			label:    text{admin: "Peso do hash", user: "Intensidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "hash_attack", Equals: true},
		},
	}

	ocrAttackFields = []fieldSpec{
		{
			name: "ocr_attack", control: ControlToggle,
			label: text{admin: "Ataque a OCR", user: "Proteger textos na imagem"},
			hint: text{
				admin: "Perturba as regiões de texto para que o OCR leia errado.",
				user:  "Dificulta a leitura automática de textos que aparecem no conteúdo.",
			},
		},
		{
			name: "lambda_ocr", control: ControlSlider,
			label:    text{admin: "Peso do OCR", user: "Intensidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "ocr_attack", Equals: true},
		},
		{
			name: "ocr_feature_weight", control: ControlSlider,
			label:    text{admin: "Peso de features do OCR", user: "Profundidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "ocr_attack", Equals: true},
		},
	}

	nsfwAttackFields = []fieldSpec{
		{
			name: "nsfw_attack", control: ControlToggle,
			label: text{admin: "Ataque a classificador NSFW", user: "Reduzir marcação automática de conteúdo"},
			hint: text{
				admin: "Afasta o embedding das classes que os classificadores de conteúdo sinalizam.",
				user:  "Reduz a chance de o conteúdo ser sinalizado automaticamente.",
			},
		},
		{
			name: "lambda_nsfw", control: ControlSlider,
			label:    text{admin: "Peso NSFW", user: "Intensidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "nsfw_attack", Equals: true},
		},
		{
			name: "nsfw_feature_weight", control: ControlSlider,
			label:    text{admin: "Peso de features NSFW", user: "Profundidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "nsfw_attack", Equals: true},
		},
	}

	faceAttackFields = []fieldSpec{
		{
			name: "face_attack", control: ControlToggle,
			label: text{admin: "Ataque a reconhecimento facial", user: "Proteger rostos"},
			hint: text{
				admin: "Perturba as regiões de rosto contra os extratores de embedding facial.",
				user:  "Dificulta o reconhecimento automático de rostos que aparecem no conteúdo.",
			},
		},
		{
			name: "lambda_face", control: ControlSlider,
			label:    text{admin: "Peso facial", user: "Intensidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "face_attack", Equals: true},
		},
		{
			name: "face_feature_weight", control: ControlSlider,
			label:    text{admin: "Peso de features faciais", user: "Profundidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "face_attack", Equals: true},
		},
		{
			name: "face_mode", control: ControlChoice,
			label: text{admin: "Modo facial", user: "Como proteger"},
			choices: []choiceSpec{
				{"disrupt", text{admin: "Disromper", user: "Tornar irreconhecível"}},
				{"impersonate", text{admin: "Personificar", user: "Parecer outra pessoa"}},
			},
			showWhen: &Condition{Field: "face_attack", Equals: true},
		},
		{
			// The reference is an upload of its own, which the client has to
			// send through the same upload path before it can be named here.
			name: "face_reference_id", control: ControlUploadID,
			label: text{admin: "Rosto de referência"},
			hint: text{
				admin: "A identidade para a qual os embeddings são empurrados. Obrigatório no modo personificar.",
				user:  "A imagem cujo rosto deve ser usado como referência.",
			},
			showWhen: &Condition{Field: "face_mode", Equals: "impersonate"},
		},
		{
			name: "face_ensemble", control: ControlToggle,
			label:    text{admin: "Ensemble facial", user: "Cobertura ampliada"},
			hint:     text{admin: "Ataca vários extratores faciais de uma vez. Mais lento."},
			showWhen: &Condition{Field: "face_attack", Equals: true},
		},
		{
			name: "face_freq_attack", control: ControlToggle,
			label:    text{admin: "Ataque no domínio da frequência", user: "Reforço adicional"},
			showWhen: &Condition{Field: "face_attack", Equals: true},
		},
		{
			name: "face_makeup_attack", control: ControlToggle,
			label:    text{admin: "Ataque estilo maquiagem", user: "Reforço adicional (padrões)"},
			showWhen: &Condition{Field: "face_attack", Equals: true},
		},
	}

	robustnessFields = []fieldSpec{
		{
			name: "compression_robust", control: ControlToggle,
			label: text{admin: "Robusto a compressão", user: "Resistir à recompressão"},
			hint: text{
				admin: "Otimiza contra recompressão, que é o que as plataformas fazem no upload.",
				user:  "Mantém o efeito depois que a plataforma recomprime o arquivo.",
			},
		},
		{
			name: "embedding_diversity", control: ControlToggle,
			label: text{admin: "Diversidade de embeddings", user: "Variar a assinatura"},
			hint:  text{admin: "Espalha o resultado no espaço de embeddings entre execuções."},
		},
		{
			name: "lambda_diversity", control: ControlSlider,
			label:    text{admin: "Peso da diversidade", user: "Intensidade"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "embedding_diversity", Equals: true},
		},
	}

	ensembleFields = []fieldSpec{
		{
			name: "ensemble_enabled", control: ControlToggle,
			label: text{admin: "Ensemble de modelos", user: "Cobertura ampliada"},
			hint: text{
				admin: "Ataca vários modelos ao mesmo tempo. Transfere melhor e custa mais tempo de GPU.",
				user:  "Protege contra mais sistemas de análise. Demora mais.",
			},
		},
		// ensemble_models is deliberately absent: its values are real model
		// names, and offering them as a control would put those names in the
		// client for every role. The default set is what runs.
	}

	visualNoiseFields = []fieldSpec{
		{
			name: "visual_noise_enabled", control: ControlToggle,
			label: text{admin: "Ruído visual"},
			hint: text{
				admin: "Ruído adicional sobre o resultado, independente do ataque adversarial.",
				user:  "Camada extra de ruído sobre o resultado.",
			},
		},
		{
			name: "visual_noise_type", control: ControlChoice,
			label: text{admin: "Tipo de ruído"},
			choices: []choiceSpec{
				{"gaussian", text{admin: "Gaussiano"}},
				{"uniform", text{admin: "Uniforme"}},
				{"salt_pepper", text{admin: "Sal e pimenta"}},
			},
			showWhen: &Condition{Field: "visual_noise_enabled", Equals: true},
		},
		{
			name: "visual_noise_intensity", control: ControlSlider,
			label:    text{admin: "Intensidade do ruído"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "visual_noise_enabled", Equals: true},
		},
	}

	audioFields = []fieldSpec{
		{
			name: "audio_perturb", control: ControlToggle,
			label: text{admin: "Perturbar áudio"},
			hint: text{
				admin: "Aplica perturbação à trilha de áudio além do vídeo.",
				user:  "Também protege o áudio do vídeo.",
			},
		},
		{
			name: "audio_intensity", control: ControlSlider,
			label:    text{admin: "Intensidade do áudio"},
			step:     ptr(0.05),
			showWhen: &Condition{Field: "audio_perturb", Equals: true},
		},
		{
			name: "audio_mode", control: ControlChoice,
			label: text{admin: "Modo do áudio"},
			// A subset of what validate_audio_mode accepts. The parameter is
			// a comma-separated list and the validator takes nine names; the
			// form offers the four that are meaningful on their own, which is
			// what the old UI did too.
			choices: []choiceSpec{
				{"combined", text{admin: "Combinado"}},
				{"psycho", text{admin: "Psicoacústico", user: "Imperceptível"}},
				{"noise", text{admin: "Ruído"}},
				{"all", text{admin: "Todos", user: "Máxima cobertura"}},
			},
			showWhen: &Condition{Field: "audio_perturb", Equals: true},
		},
	}

	metadataFields = []fieldSpec{
		{
			name: "metadata_clean", control: ControlToggle,
			label: text{admin: "Limpar metadados"},
			hint: text{
				admin: "Remove EXIF, XMP e o restante das marcas do arquivo de saída.",
				user:  "Remove informações escondidas no arquivo, como local e equipamento.",
			},
		},
		{
			name: "metadata_mode", control: ControlChoice,
			label: text{admin: "Modo dos metadados"},
			choices: []choiceSpec{
				{"strip", text{admin: "Remover"}},
				{"spoof", text{admin: "Substituir", user: "Substituir por valores genéricos"}},
			},
			showWhen: &Condition{Field: "metadata_clean", Equals: true},
		},
	}
)

func advanced(id string, title text, groups ...[]fieldSpec) groupSpec {
	fields := []fieldSpec{}
	for _, group := range groups {
		fields = append(fields, group...)
	}
	return groupSpec{id: id, title: title, advanced: true, fields: fields}
}

var modules = []moduleSpec{
	{
		id:      "hide_video_1",
		name:    text{admin: "Hide Video 1"},
		summary: text{admin: "Perturbação adversarial contra detecção e classificação.", user: "Proteção principal para vídeos."},
		groups: []groupSpec{
			{
				id: "target", title: text{admin: "O que proteger"},
				fields: []fieldSpec{clipTargetField, targetModelField},
			},
			{
				id: "strength", title: text{admin: "Intensidade e velocidade"},
				fields: []fieldSpec{qualityField, epsField},
			},
			advanced("tuning", text{admin: "Ajuste fino"},
				[]fieldSpec{methodField, yoloModeField, lambdaYoloField, lambdaClipField, batchSizeField}),
			advanced("extras", text{admin: "Proteções adicionais"},
				robustnessFields, hashAttackFields, ensembleFields, visualNoiseFields, audioFields, metadataFields),
		},
	},
	{
		id:      "hide_video_2",
		name:    text{admin: "Hide Video 2"},
		summary: text{admin: "Esteganografia LSB, sem GPU.", user: "Proteção leve e rápida para vídeos."},
		groups: []groupSpec{
			{
				id: "lsb", title: text{admin: "Modo"},
				fields: []fieldSpec{
					{
						name: "lsb_mode", control: ControlChoice,
						label: text{admin: "Modo LSB", user: "Modo"},
						hint: text{
							admin: "Cloak perturba o bit menos significativo; embed grava uma carga.",
							user:  "Proteger altera o mínimo necessário do arquivo.",
						},
						choices: []choiceSpec{
							{"cloak", text{admin: "Cloak", user: "Proteger"}},
							{"embed", text{admin: "Embed", user: "Marcar"}},
						},
					},
					{
						name: "lsb_intensity", control: ControlSlider,
						label: text{admin: "Intensidade"}, step: ptr(0.05),
					},
					{
						name: "lsb_affect_bits", control: ControlNumber,
						label: text{admin: "Bits afetados"},
						hint: text{
							admin: "Quantos bits menos significativos são tocados. Acima de 1 pode ficar visível.",
							user:  "Mais bits protegem mais e podem ficar visíveis.",
						},
						step: ptr(1),
					},
				},
			},
			advanced("extras", text{admin: "Proteções adicionais"},
				ocrAttackFields, faceAttackFields, metadataFields),
		},
	},
	{
		id:      "hide_video_3",
		name:    text{admin: "Hide Video 3"},
		summary: text{admin: "Ataque a OCR e áudio sobre o motor adversarial.", user: "Proteção para vídeos com texto e locução."},
		groups: []groupSpec{
			{
				id: "ocr", title: text{admin: "Texto no vídeo"},
				// Not the shared toggle: OCR is the point of this module, so
				// its weights are always visible and the toggle would only be
				// a way to turn the module off.
				fields: []fieldSpec{
					{
						name: "lambda_ocr", control: ControlSlider,
						label: text{admin: "Peso do OCR", user: "Intensidade sobre o texto"},
						step:  ptr(0.05),
					},
					{
						name: "ocr_feature_weight", control: ControlSlider,
						label: text{admin: "Peso de features do OCR", user: "Profundidade"},
						step:  ptr(0.05),
					},
				},
			},
			{
				id: "strength", title: text{admin: "Intensidade e velocidade"},
				fields: []fieldSpec{qualityField, epsField},
			},
			advanced("extras", text{admin: "Proteções adicionais"},
				audioFields, metadataFields),
		},
	},
	{
		id:      "hide_video_4",
		name:    text{admin: "Hide Video 4"},
		summary: text{admin: "Ataque adversarial de ASR contra transcrição automática.", user: "Proteção da fala em vídeos."},
		groups: []groupSpec{
			{
				id: "asr", title: text{admin: "Transcrição"},
				fields: []fieldSpec{
					{
						name: "hv4_target_text", control: ControlText,
						label: text{
							admin: "Transcrição alvo",
							user:  "O que a transcrição automática deve entender",
						},
						// Both wordings used to say the field could be left
						// empty, and neither mode they described exists:
						// jobconfig refuses an empty target for this module,
						// as backend/api/routes_process.py always has and as
						// the pipeline itself does. A form that instructs a
						// person to do the one thing the route rejects is
						// worse than a form with no hint.
						hint: text{
							admin: "Obrigatório: é o texto para o qual a transcrição é empurrada.",
							user:  "Obrigatório: é o que a transcrição automática deve passar a entender.",
						},
						placeholder: "silêncio",
					},
					{
						name: "hv4_language", control: ControlText,
						label:       text{admin: "Idioma"},
						hint:        text{admin: "Código de duas letras, como pt ou en."},
						placeholder: "pt",
					},
				},
			},
			advanced("tuning", text{admin: "Ajuste fino"}, []fieldSpec{
				{
					name: "hv4_model", control: ControlChoice,
					label: text{admin: "Tamanho do modelo", user: "Profundidade da análise"},
					hint:  text{admin: "Modelos maiores transferem melhor e custam mais tempo de GPU."},
					choices: []choiceSpec{
						{"tiny", text{admin: "Tiny", user: "Rápida"}},
						{"base", text{admin: "Base", user: "Média"}},
						{"small", text{admin: "Small", user: "Alta"}},
					},
				},
				{
					name: "hv4_epsilon", control: ControlSlider,
					label: text{admin: "Intensidade"}, step: ptr(0.001),
				},
				{
					name: "hv4_steps", control: ControlNumber,
					label: text{admin: "Passos"},
					hint:  text{admin: "Mais passos convergem melhor e ocupam a GPU por mais tempo."},
					step:  ptr(10),
				},
			}),
			advanced("extras", text{admin: "Proteções adicionais"}, metadataFields),
		},
	},
	{
		id:      "hide_video_5",
		name:    text{admin: "Hide Video 5"},
		summary: text{admin: "Defesa combinada com triagem de conteúdo.", user: "Proteção reforçada para vídeos."},
		groups: []groupSpec{
			{
				id: "strength", title: text{admin: "Intensidade e velocidade"},
				fields: []fieldSpec{qualityField, epsField},
			},
			// HV5 owns its parameters rather than sharing HV1-HV4's, so the
			// module can change without disturbing them. That is why these names
			// look like duplicates of fields above and are not.
			advanced("hv5-tuning", text{admin: "Ajuste fino"}, []fieldSpec{
				{
					name: "hv5_diversity_intensity", control: ControlSlider,
					label: text{admin: "Diversidade de embeddings", user: "Variação da assinatura"},
					step:  ptr(0.05),
				},
				{
					name: "hv5_ensemble_enabled", control: ControlToggle,
					label: text{admin: "Ensemble de modelos", user: "Cobertura ampliada"},
					hint: text{
						admin: "Ataca vários modelos ao mesmo tempo. Transfere melhor e custa mais tempo de GPU.",
						user:  "Protege contra mais sistemas de análise. Demora mais.",
					},
				},
				{
					name: "hv5_ensemble_profile", control: ControlChoice,
					label: text{admin: "Perfil do ensemble", user: "Quanto ampliar"},
					choices: []choiceSpec{
						{"light", text{admin: "Leve"}},
						{"balanced", text{admin: "Equilibrado"}},
					},
					showWhen: &Condition{Field: "hv5_ensemble_enabled", Equals: true},
				},
				{
					name: "hv5_compression_robust", control: ControlToggle,
					label: text{admin: "Robusto a compressão", user: "Resistir à recompressão"},
					hint: text{
						admin: "Otimiza contra recompressão, que é o que as plataformas fazem no upload.",
						user:  "Mantém o efeito depois que a plataforma recomprime o arquivo.",
					},
				},
				{
					name: "hv5_compression_quality_min", control: ControlNumber,
					label:    text{admin: "Qualidade mínima simulada"},
					step:     ptr(1),
					showWhen: &Condition{Field: "hv5_compression_robust", Equals: true},
				},
				{
					name: "hv5_compression_quality_max", control: ControlNumber,
					label:    text{admin: "Qualidade máxima simulada"},
					step:     ptr(1),
					showWhen: &Condition{Field: "hv5_compression_robust", Equals: true},
				},
			}),
			advanced("hv5-extras", text{admin: "Proteções adicionais"}, []fieldSpec{
				{
					name: "hv5_visual_noise_enabled", control: ControlToggle,
					label: text{admin: "Ruído visual"},
				},
				{
					name: "hv5_visual_noise_type", control: ControlChoice,
					label: text{admin: "Tipo de ruído"},
					choices: []choiceSpec{
						{"gaussian", text{admin: "Gaussiano"}},
						{"uniform", text{admin: "Uniforme"}},
						{"salt_pepper", text{admin: "Sal e pimenta"}},
					},
					showWhen: &Condition{Field: "hv5_visual_noise_enabled", Equals: true},
				},
				{
					name: "hv5_visual_noise_intensity", control: ControlSlider,
					label:    text{admin: "Intensidade do ruído"},
					step:     ptr(0.05),
					showWhen: &Condition{Field: "hv5_visual_noise_enabled", Equals: true},
				},
				{
					name: "hv5_audio_perturb", control: ControlToggle,
					label: text{admin: "Perturbar áudio"},
					hint:  text{admin: "Aplica perturbação à trilha de áudio além do vídeo.", user: "Também protege o áudio do vídeo."},
				},
				{
					name: "hv5_audio_intensity", control: ControlSlider,
					label:    text{admin: "Intensidade do áudio"},
					step:     ptr(0.05),
					showWhen: &Condition{Field: "hv5_audio_perturb", Equals: true},
				},
			}, metadataFields),
		},
	},
	{
		id:      "hide_image_1",
		name:    text{admin: "Hide Image 1"},
		summary: text{admin: "Perturbação adversarial em imagens.", user: "Proteção principal para imagens."},
		groups: []groupSpec{
			{
				id: "target", title: text{admin: "O que proteger"},
				fields: []fieldSpec{clipTargetField, targetModelField},
			},
			{
				id: "strength", title: text{admin: "Intensidade e velocidade"},
				fields: []fieldSpec{qualityField, epsField},
			},
			advanced("tuning", text{admin: "Ajuste fino"},
				[]fieldSpec{methodField, yoloModeField, lambdaYoloField, lambdaClipField}),
			advanced("extras", text{admin: "Proteções adicionais"},
				robustnessFields, hashAttackFields, visualNoiseFields, metadataFields),
		},
	},
	{
		id:      "hide_image_2",
		name:    text{admin: "Hide Image 2"},
		summary: text{admin: "Ataques combinados: OCR, rosto, NSFW e hash.", user: "Proteção completa para imagens."},
		groups: []groupSpec{
			{
				id: "strength", title: text{admin: "Intensidade e velocidade"},
				fields: []fieldSpec{qualityField, epsField},
			},
			{
				id: "attacks", title: text{admin: "O que proteger"},
				fields: concat(ocrAttackFields, faceAttackFields, nsfwAttackFields, hashAttackFields),
			},
			advanced("extras", text{admin: "Proteções adicionais"},
				robustnessFields, visualNoiseFields, metadataFields),
		},
	},
}

func concat(groups ...[]fieldSpec) []fieldSpec {
	out := []fieldSpec{}
	for _, group := range groups {
		out = append(out, group...)
	}
	return out
}
