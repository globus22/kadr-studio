"""Export editable timing and shot notes, not a falsely approved B1 manifest."""
import subprocess,re,shutil,json
from pathlib import Path
from runtime import ROOT
def seconds(ts):
    h,m,s=ts.replace(',','.').split(':')
    return round(int(h)*3600+int(m)*60+float(s),3)
def read_captions(path):
    cues=[]
    for block in path.read_text('utf-8-sig').strip().split('\n\n'):
        _,times,text=block.split('\n',2)
        a,b=map(seconds,times.split(' --> '))
        cues.append(dict(start=a,end=b,text=text))
    return cues

def validate_captions(cues, scenes):
    """Require the rendered stickman's captions to cover the original narration."""
    end=0
    for cue in cues:
        if cue['start'] != end or cue['end'] <= cue['start']:
            raise ValueError('Титры должны начинаться с первого кадра и идти без пропусков.')
        end=cue['end']
    visible=''.join(cue['text'] for cue in cues)
    spoken=''.join(scene['text'] for scene in scenes)
    if not cues or re.sub(r'\s+','',visible) != re.sub(r'\s+','',spoken):
        raise ValueError('Титры не совпадают с текстом сцен.')

def export(f,data,cues=None):
    if cues is None:
        cues=read_captions(f/'captions.srt')
    words=[]
    for cue in cues:
        a,b,text=cue['start'],cue['end'],cue['text']
        ws=text.split()
        for k,w in enumerate(ws):
            words.append(dict(word=w,start=round(a+(b-a)*k/len(ws),5),end=round(a+(b-a)*(k+1)/len(ws),5)))
    node=shutil.which('node')
    method='native SRT'
    if node:
        try:
            r=subprocess.run([node,str(ROOT/'words.mjs')],input=json.dumps(dict(words=words)).encode(),timeout=15,capture_output=True,check=True)
            cues=json.loads(r.stdout);method='Stickman Video Director c39778a / groupWords'
        except (OSError,subprocess.SubprocessError,ValueError):pass
    out=dict(format='kadr-storyboard-1',width=720,height=1280,fps=30,engine=method,
             notes='Раскадровка для переноса в B1. Примерные границы слов. Нужны собственные слои, движения и проверка сцен.',
             shots=data['scenes'],captions=cues)
    (f/'director.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8')
    shutil.copyfile(ROOT/'NOTICE.txt',f/'NOTICE.txt')

