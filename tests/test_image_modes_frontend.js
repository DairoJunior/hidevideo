const test = require('node:test')
const assert = require('node:assert/strict')

const ImageModes = require('../frontend/js/image-modes.js')

test('regular image request contains only the profile and shared simple controls', () => {
  const request = ImageModes.buildRequest('upload-1', 'hide_image_1', 'auto', {
    image_profile: 'strong',
    visual_noise_enabled: true,
    visual_noise_type: 'uniform',
    visual_noise_intensity: 0.4,
    metadata_clean: true,
    metadata_mode: 'strip',
    clip_target_text: 'forged',
    method: 'fgsm',
    quality: 'preview',
    lambda_clip: 0,
  }, false)
  assert.deepEqual(request, {
    video_id: 'upload-1', hide_mode: 'hide_image_1', execution_route: 'auto',
    image_profile: 'strong',
    visual_noise_enabled: true, visual_noise_type: 'uniform', visual_noise_intensity: 0.4,
    metadata_clean: true, metadata_mode: 'strip',
  })
})

test('image profile accepts only fast or strong', () => {
  assert.equal(ImageModes.normalizeProfile('fast'), 'fast')
  assert.equal(ImageModes.normalizeProfile('strong'), 'strong')
  assert.equal(ImageModes.normalizeProfile('forged'), 'strong')
})
