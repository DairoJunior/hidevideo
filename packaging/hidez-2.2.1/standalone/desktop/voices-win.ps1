$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$speaker = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
  if ($env:HIDEZ_SPEECH_MODE -eq 'list') {
    $voices = @($speaker.GetInstalledVoices() | Where-Object Enabled | ForEach-Object {
      @{ name = $_.VoiceInfo.Name; language = $_.VoiceInfo.Culture.Name.Replace('-', '_') }
    })
    ConvertTo-Json -InputObject $voices -Compress
  } elseif ($env:HIDEZ_SPEECH_MODE -eq 'render') {
    $speaker.SelectVoice($env:HIDEZ_SPEECH_VOICE)
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(24000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
    $speaker.SetOutputToWaveFile($env:HIDEZ_SPEECH_OUTPUT, $format)
    $speaker.Speak([IO.File]::ReadAllText($env:HIDEZ_SPEECH_INPUT))
  } else { throw 'Operação de voz inválida.' }
} finally { $speaker.Dispose() }
