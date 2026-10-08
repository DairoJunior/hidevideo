'use strict'

const ProcessRequest = require('../frontend/js/process-request.js')
const HV4 = require('../frontend/js/hv4.js')
const HV5 = require('../frontend/js/hv5.js')
const HV6 = require('../frontend/js/hv6.js')
const HV7 = require('../frontend/js/hv7.js')
const MediaTools = require('../frontend/js/media-tools.js')
const HV2Variations = require('../frontend/js/hv2-variations.js')

const poisonedEnvelope = Object.freeze({
  video_id: 'stale-upload',
  hide_mode: 'hide_video_7',
  execution_route: 'cloud',
  execution_device: 'gpu',
})

function mediaId(mode) {
  return `contract-${mode}`
}

function legacyPayload(mode, fields = {}) {
  return ProcessRequest.buildLegacyRequest(mediaId(mode), mode, 'local', {
    ...poisonedEnvelope,
    target_model: 'both',
    method: 'pgd',
    quality: 'fast',
    eps: 4 / 255,
    audio_perturb: false,
    audio_intensity: 0.5,
    audio_mode: 'combined',
    visual_noise_enabled: false,
    visual_noise_type: 'gaussian',
    visual_noise_intensity: 0.25,
    metadata_clean: true,
    metadata_mode: 'strip',
    ...fields,
  })
}

function buildMatrix() {
  const hv4Fields = {
    ...poisonedEnvelope,
    ...HV4.buildHV4Fields({
      targetText: 'laboratory contract',
      language: 'en',
      model: 'base',
      epsilon: 0.01,
      steps: 150,
    }),
    visual_noise_enabled: false,
    visual_noise_type: 'uniform',
    visual_noise_intensity: 0.2,
    metadata_clean: true,
    metadata_mode: 'strip',
  }
  const hv5Fields = {
    ...poisonedEnvelope,
    ...HV5.buildHV5Fields({
      lsbMode: 'cloak',
      lsbIntensity: 80,
      lsbBits: 1,
      diversityIntensity: 30,
      compressionRobust: true,
      ensembleEnabled: true,
      ensembleProfile: 'balanced',
      visualNoiseEnabled: false,
      visualNoiseType: 'gaussian',
      visualNoiseIntensity: 25,
      audioEnabled: false,
      audioMode: 'combined',
      audioIntensity: 50,
    }),
    metadata_clean: true,
    metadata_mode: 'strip',
  }
  const hv6Fields = {
    ...poisonedEnvelope,
    ...HV6.buildHV6Fields({
      strategy: 'hybrid',
      strength: 'balanced',
      facePolicy: 'continuous',
      visualEnabled: false,
      visualType: 'gaussian',
      visualIntensity: 25,
      audioEnabled: false,
      audioProfile: 'balanced',
      audioIntensity: 35,
      metadataEnabled: true,
      metadataMode: 'strip',
    }),
  }
  const hv7Fields = {
    ...poisonedEnvelope,
    ...HV7.buildHV7Fields({
      upload: { uploadId: 'b2b462da-276e-4b07-b5dd-1e3168a48128', filename: 'overlay.mp3', status: 'available' },
      gainMode: 'original',
    }, {
      hv2_robustness: 'dct_qim_ecc',
      hv2_variation_mode: 'automatic', hv2_variation_count: 5, hv2_variation_template_ids: [],
      lsb_mode: 'cloak', lsb_intensity: 0.8, lsb_affect_bits: 1,
      audio_perturb: true, audio_mode: 'combined', audio_intensity: 0.5,
      visual_noise_enabled: true, visual_noise_type: 'gaussian', visual_noise_intensity: 0.25,
      metadata_clean: true, metadata_mode: 'strip',
    }, false),
  }

  return {
    hide_video_1: legacyPayload('hide_video_1'),
    hide_video_2: legacyPayload('hide_video_2', {
      lsb_mode: 'cloak',
      lsb_intensity: 0.8,
      lsb_affect_bits: 1,
      ...HV2Variations.buildFields(
        HV2Variations.setAutomaticCount(
          HV2Variations.selectMode(HV2Variations.defaultState(), 'automatic'),
          5,
        ),
      ),
    }),
    hide_video_3: legacyPayload('hide_video_3', {
      audio_perturb: true,
      ocr_attack: true,
    }),
    hide_video_4: HV4.buildHV4Request(mediaId('hide_video_4'), 'local', hv4Fields),
    hide_video_5: HV5.buildHV5Request(mediaId('hide_video_5'), 'local', hv5Fields),
    hide_video_6: HV6.buildHV6Request(mediaId('hide_video_6'), 'local', hv6Fields),
    hide_video_7: HV7.buildHV7Request(mediaId('hide_video_7'), 'local', hv7Fields),
    hide_image_1: legacyPayload('hide_image_1', { audio_perturb: false }),
    hide_image_2: legacyPayload('hide_image_2', {
      audio_perturb: false,
      face_attack: true,
      ocr_attack: true,
      nsfw_attack: true,
      hash_attack: true,
    }),
    media_tools: MediaTools.buildRequest(mediaId('media_tools'), 'local', {
      ...poisonedEnvelope,
      visual_noise_enabled: true,
      visual_noise_type: 'salt_pepper',
      visual_noise_intensity: 0.2,
      metadata_clean: true,
      metadata_mode: 'strip',
      metadata_seed: 7,
      metadata_include_location: false,
    }),
  }
}

if (require.main === module) {
  process.stdout.write(`${JSON.stringify(buildMatrix())}\n`)
}

module.exports = { buildMatrix }
