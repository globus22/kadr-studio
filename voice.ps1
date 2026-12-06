# Receive the entire script as data. No user-controlled PowerShell expressions.
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $request = [IO.File]::ReadAllText((Join-Path $PWD 'input.json')) | ConvertFrom-Json
    $voices = @($s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -like 'ru-*' })
    $match = @($voices | Where-Object { $_.VoiceInfo.Gender.ToString() -eq $request.gender })
    if (!$match.Count) { throw 'Voice unavailable' }
    $s.SelectVoice($match[0].VoiceInfo.Name)
    $s.Rate = 2
    $format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(22050, 16, 1)
    $i = 0
    foreach ($line in $request.lines) {
        $s.SetOutputToWaveFile((Join-Path $PWD "$i.wav"), $format)
        $s.Speak([string]$line)
        $s.SetOutputToNull()
        $i++
    }
} finally {
    $s.Dispose()
}
