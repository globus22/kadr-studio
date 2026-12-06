"""Local Python runtime and optional offline speech recognition."""
import os,sys,subprocess,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parent

LIB=ROOT/'.packages'
for p in (LIB,):
    if p.is_dir():sys.path.insert(0,str(p))
import imageio_ffmpeg
FF=imageio_ffmpeg.get_ffmpeg_exe()
model_dir=ROOT/'.model'
if (ROOT/'.model/model.bin').exists():model_dir=ROOT/'.model'
asr=(model_dir/'model.bin').is_file()
lock=threading.Lock()
_model=None
def transcribe(path,timed=False):
    global _model
    if not asr:raise ValueError('Сначала запустите Setup-ASR.cmd для загрузки модели.')
    with lock:
        try:
            # Local input only. Supply our own generated path, disallow network and playlist demuxers.
            raw=subprocess.run([FF,'-nostdin','-loglevel','error','-protocol_whitelist','file',
                '-format_whitelist','mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,mp3,wav,ogg,flac,aac,avi',
                '-i',str(path),'-vn','-map','0:a:0','-t','601','-ac','1','-ar','16000','-f','s16le','-'],
                capture_output=True,timeout=90,check=True).stdout
        except subprocess.SubprocessError:raise ValueError('Не удалось прочитать звук. Попробуйте MP4, WAV или MP3.') from None
        if len(raw)>600*32000:raise ValueError('Разделите файл на фрагменты до 10 минут.')
        if len(raw)<8000:raise ValueError('В записи слишком мало звука.')
        import numpy as np
        samples=np.frombuffer(raw,dtype='<i2').astype('float32')/32768
        if np.max(np.abs(samples))<0.001:raise ValueError('Запись слишком тихая.')
        if _model is None:
            from faster_whisper import WhisperModel
            _model=WhisperModel(str(model_dir),device='cpu',compute_type='int8',local_files_only=True,cpu_threads=4)
        segs=_model.transcribe(samples,language='ru',beam_size=3,condition_on_previous_text=False,word_timestamps=timed)[0]
        if timed:
            return [dict(start=w.start,end=w.end,text=w.word.strip()) for seg in segs for w in (seg.words or []) if w.word.strip()]
        text=' '.join(s.text.strip() for s in segs).strip()
        if not text:raise ValueError('Не удалось распознать речь.')
        return text


