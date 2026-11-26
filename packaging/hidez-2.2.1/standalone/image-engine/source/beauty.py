"""Local cosmetic retouching in the native luminance plane, one frame at a time."""
import base64
import json
import math
import subprocess
from contextlib import ExitStack
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


class BeautyError(ValueError):
    pass


TEXTURES = ("natural", "gaussian", "uniform", "salt_pepper")


@lru_cache(maxsize=3)
def grain_pattern(texture):
    # Sample once in face coordinates. Drawing fresh grain on each video frame flickers.
    rng = np.random.default_rng(24329)
    size = (144, 144)
    if texture == "gaussian":
        return np.clip(rng.normal(0, 16, size), -48, 48).astype(np.float32)
    if texture == "uniform":
        return rng.uniform(-23, 23, size).astype(np.float32)
    if texture == "salt_pepper":
        sample = rng.random(size)
        return np.select([sample < .05, sample > .95], [-52., 52.], default=0.).astype(np.float32)
    raise BeautyError("Escolha uma textura facial disponível.")


def face_mask(luma, chroma, box):
    """Fit a closed, feathered face outline. Only its perimeter follows image edges."""
    x, y, w, h = box
    height, width = luma.shape
    if min(w, h) < 12:
        return None
    angle = np.arange(96, dtype=np.float32) * (2 * np.pi / 96)
    vertical = np.sin(angle)
    # A frontal detector encloses the inner features; extend to the hairline and chin.
    dx = .455 * w * np.cos(angle) * (1 - .19 * np.maximum(vertical, 0)**2)
    dy = h * vertical * np.where(vertical < 0, .52, .61).astype(np.float32)
    cx, cy = x + .5*w, y + .47*h
    scales = np.linspace(.84, 1.16, 25, dtype=np.float32)
    sample_scales = np.concatenate((np.array([.52,.61,.70], dtype=np.float32), scales))
    mx = cx + dx[:, None] * sample_scales
    my = cy + dy[:, None] * sample_scales
    # Compare color on opposite sides of each candidate edge, in face coordinates.
    edges = np.zeros((len(angle), len(scales)-4), np.float32)
    for plane, divisor in ((luma, 1), (chroma[0], 2), (chroma[1], 2)):
        samples = cv2.remap(plane, (mx+.5)/divisor-.5, (my+.5)/divisor-.5,
                            cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
        interior = np.median(samples[:, :3], axis=1, keepdims=True)
        inner, outer = samples[:, 3:-4], samples[:, 7:]
        # Prefer the first edge leaving the face (e.g. forehead to hair)
        # over a second strong edge further out (e.g. hair to background).
        edges += np.abs(outer-inner) - 1.2*np.abs(inner-interior)
    candidates = scales[2:-2]
    edges = (np.roll(edges, 1, axis=0) + 2*edges + np.roll(edges, -1, axis=0)) / 4
    scores = edges - 180*np.abs(candidates-1)
    offsets = candidates[np.argmax(scores, axis=1)]
    radii = sum(k*np.roll(offsets, i) for i,k in ((-2,1),(-1,4),(0,6),(1,4),(2,1))) / 16
    contour = np.rint(np.column_stack((cx+dx*radii, cy+dy*radii))).astype(np.int32)
    x0, y0 = np.maximum(contour.min(axis=0)-1, 0)
    x1, y1 = np.minimum(contour.max(axis=0)+2, (width, height))
    if x1 <= x0 or y1 <= y0:
        return None
    inside = np.zeros((y1-y0, x1-x0), np.uint8)
    cv2.fillPoly(inside, [contour - (x0,y0)], 1)
    distance = cv2.distanceTransform(inside, cv2.DIST_L2, 5)
    weight = np.minimum(distance/max(1., .025*min(w,h)), 1.)
    return np.s_[y0:y1, x0:x1], weight


def selected_effects(request):
    if "texture" in request and "effects" in request:
        raise BeautyError("Configuração de efeitos ambígua.")
    if "effects" not in request:
        texture = request.get("texture", "natural")
        if texture not in TEXTURES:
            raise BeautyError("Escolha uma textura facial disponível.")
        return ("natural",) if texture == "natural" else ("natural", texture)
    values = request["effects"]
    if not isinstance(values, list) or not 1 <= len(values) <= len(TEXTURES):
        raise BeautyError("Selecione pelo menos um efeito facial válido.")
    ordered = tuple(effect for effect in TEXTURES if effect in values)
    if len(ordered) != len(values):
        raise BeautyError("A lista de efeitos faciais é inválida.")
    return ordered


def smooth_skin(frame, width, height, boxes, strength, effects=("natural",)):
    if isinstance(effects, str):
        effects = selected_effects({"texture": effects})
    if not strength or not boxes:
        return 0
    luma = frame[:height]
    chroma = frame[height:].reshape(2, height // 2, width // 2)
    source = luma.copy() if len(boxes) > 1 else luma
    covered = np.zeros(luma.shape, np.float32) if len(boxes) > 1 else None
    changed = 0
    for box in boxes:
        region = face_mask(source, chroma, box)
        if region is None:
            continue
        bounds, weight = region
        roi = source[bounds]
        h, w = roi.shape
        if "natural" in effects:
            diameter = max(5, min(15, (round(min(w,h)*.026)//2)*2+1))
            finish = cv2.bilateralFilter(roi, diameter, 28, diameter*.65).astype(np.float32)
            # Lift midtones slightly even when the source skin is already smooth.
            finish += 7 * np.maximum(0, 1 - ((finish - 128) / 112) ** 2)
        else:
            finish = roi.astype(np.float32)
        for texture in effects:
            if texture != "natural":
                interpolation = cv2.INTER_NEAREST if texture == "salt_pepper" else cv2.INTER_LINEAR
                finish += cv2.resize(grain_pattern(texture), (w, h), interpolation=interpolation)
        adjustment = np.rint((finish-roi)*weight*strength).astype(np.int16)
        result = np.clip(roi.astype(np.int16)+adjustment,0,255).astype(np.uint8)
        if covered is None:
            changed += np.count_nonzero(adjustment)
            luma[bounds] = result
        else:
            apply = weight > covered[bounds]
            changed += np.count_nonzero(adjustment[apply])
            np.copyto(luma[bounds], result, where=apply)
            np.maximum(covered[bounds], weight, out=covered[bounds])
    return int(changed)


class FaceLocator:
    def __init__(self):
        self.detector = cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
        if self.detector.empty():
            raise BeautyError("O detector de rostos da maquiagem está indisponível.")
        self.previous = []

    def locate(self, luma):
        h,w = luma.shape
        scale = min(1, 640/max(h,w))
        small = cv2.resize(luma, (max(1,round(w*scale)),max(1,round(h*scale))), interpolation=cv2.INTER_AREA)
        detections = self.detector.detectMultiScale(small, 1.12, 6, minSize=(25,25))
        boxes = []
        remaining = list(self.previous)
        for raw in detections:
            box = np.asarray(raw, dtype=np.float64)/scale
            if remaining:
                distances = [np.linalg.norm((box-old)/np.maximum(1,box[[2,3,2,3]])) for old in remaining]
                closest = int(np.argmin(distances))
                if distances[closest] < .30:
                    box = .7*box + .3*remaining.pop(closest)
            boxes.append(box)
        self.previous = boxes
        return [tuple(int(round(v)) for v in box) for box in boxes]


def metadata(probe, source, preview=False):
    cmd = [probe,'-v','error','-select_streams','v:0','-show_streams',*(() if preview else ('-show_frames',)),
           '-show_entries','stream=width,height,pix_fmt,color_range,color_space,color_transfer,color_primaries,avg_frame_rate,sample_aspect_ratio,nb_frames,duration:stream_side_data=rotation'+('' if preview else ':frame=best_effort_timestamp_time,interlaced_frame'),
           '-of','json',source]
    data = json.loads(subprocess.check_output(cmd,timeout=180))
    if not data.get('streams') or (not preview and not data.get('frames')):
        raise BeautyError("Não encontrei uma faixa de vídeo legível.")
    stream = data['streams'][0]
    times = data.get('frames',[])
    w,h = stream['width'],stream['height']
    if (stream.get('pix_fmt') not in ('yuv420p','yuvj420p') or w%2 or h%2 or
            w*h>4096*2160 or any(f.get('interlaced_frame') for f in times) or
            stream.get('color_transfer') in ('smpte2084','arib-std-b67')):
        raise BeautyError("Esta versão aceita vídeo SDR progressivo em 8 bits e formato 4:2:0, até 4K.")
    fps = Fraction(stream['avg_frame_rate'])
    if fps<=0 or fps>120:
        raise BeautyError("A taxa de quadros não é compatível com a maquiagem.")
    start = float(times[0]['best_effort_timestamp_time']) if times else 0
    if abs(start)>.002 or any(abs(float(f['best_effort_timestamp_time'])-start-i/float(fps))>.002 for i,f in enumerate(times)):
        raise BeautyError("Esta versão aceita vídeos com taxa de quadros constante e início em zero.")
    rotation = sum(int(s.get('rotation',0)) for s in stream.get('side_data_list',[])) % 360
    if rotation not in (0,90,180,270):
        raise BeautyError("Esta rotação de vídeo não é compatível.")
    if rotation in (90,270):
        w,h=h,w
    count = len(times) if times else int(stream.get('nb_frames') or round(float(stream.get('duration') or 0)*float(fps)))
    if count < 1:
        if preview:
            return metadata(probe,source)
        raise BeautyError("Não encontrei quadros neste vídeo.")
    return stream,w,h,fps,count,rotation


def thumb(raw,w,h,box):
    bgr=cv2.cvtColor(raw.reshape(h*3//2,w),cv2.COLOR_YUV2BGR_I420)
    if box:
        x,y,bw,bh=box
        bgr=bgr[max(0,y-bh//5):min(h,y+bh+bh//5),max(0,x-bw//4):min(w,x+bw+bw//4)]
    ratio=min(1,440/max(bgr.shape[:2]))
    view=cv2.resize(bgr,(max(1,round(bgr.shape[1]*ratio)),max(1,round(bgr.shape[0]*ratio))),interpolation=cv2.INTER_AREA)
    ok,png=cv2.imencode('.png',view)
    if not ok:
        raise BeautyError("Não foi possível montar a comparação.")
    return 'data:image/png;base64,'+base64.b64encode(png).decode('ascii')


def run(request, progress):
    cv2.setNumThreads(2)
    source=Path(request['input'])
    strength=request.get('strength')
    effects = selected_effects(request)
    if not source.is_file() or type(strength) not in (int,float) or not 0<strength<=1:
        raise BeautyError("Selecione um vídeo e uma intensidade válida.")
    ff,probe=request['ffmpeg'],request['ffprobe']
    preview=request['op']=='beauty_preview'
    stream,w,h,fps,count,rotation=metadata(probe,str(source),preview=preview)
    frame_bytes=w*h*3//2
    locator=FaceLocator()
    decode=[ff,'-nostdin','-v','error']
    if preview:
        second=float(request.get('second',1))
        if not math.isfinite(second) or second<0: raise BeautyError("O instante da prévia é inválido.")
        second=min(second,(count-1)/float(fps))
        decode+=['-ss',str(second)]
    decode+=['-i',str(source),'-map','0:v:0','-fps_mode','passthrough','-pix_fmt','yuv420p']
    if preview:
        data=subprocess.check_output(decode+['-frames:v','1','-f','rawvideo','pipe:1'],timeout=40)
        if len(data)!=frame_bytes: raise BeautyError("Não foi possível ler o quadro da prévia.")
        frame=np.frombuffer(data,np.uint8).reshape(h*3//2,w).copy()
        boxes=locator.locate(frame[:h])
        box=max(boxes,key=lambda b:b[2]*b[3]) if boxes else None
        before=thumb(frame,w,h,box)
        smooth_skin(frame,w,h,boxes,strength,effects)
        return dict(before=before,after=thumb(frame,w,h,box),faces=len(boxes),second=second,duration=count/float(fps))
    output=Path(request['output'])
    intermediate = request.get('renderIntermediate') is True
    extension = '.mkv' if intermediate else '.mp4'
    if not output.is_absolute() or output.exists() or output.suffix.lower() != extension:
        raise BeautyError(f"Selecione um novo destino {extension[1:].upper()}.")
    sar=stream.get('sample_aspect_ratio','1:1')
    sar=Fraction(sar.replace(':','/')) if sar not in ('N/A','0:1','') else Fraction(1)
    if rotation in (90,270): sar=1/sar
    colors=[]
    for key,option in [('color_range','-color_range'),('color_space','-colorspace'),('color_transfer','-color_trc'),('color_primaries','-color_primaries')]:
        value=stream.get(key)
        if value and value not in ('unknown','unspecified','reserved'): colors += [option,value]
    encode=[ff,'-nostdin','-v','error','-n','-f','rawvideo','-pixel_format','yuv420p',
            '-video_size',f'{w}x{h}','-framerate',str(fps),*colors,'-i','pipe:0','-i',str(source),
            '-map','0:v:0','-map','1:a?','-map_metadata','-1','-map_chapters','-1',
            '-vf',f'setsar={sar.numerator}/{sar.denominator}','-c:a','copy',*colors]
    if intermediate:
        # RenderJobs performs the delivery encode after this private lossless stage.
        encode += ['-c:v','ffv1','-avoid_negative_ts','disabled']
    else:
        encode += ['-c:v','libx264','-crf','16','-preset','fast','-movflags','+faststart']
    encode.append(str(output))
    processed=modified=peak=0
    try:
        with ExitStack() as cleanup:
            def start(args,**kwargs):
                proc=subprocess.Popen(args,stderr=subprocess.DEVNULL,**kwargs)
                cleanup.callback(proc.wait)
                cleanup.callback(proc.kill)
                return proc
            decoder=start(decode+['-f','rawvideo','pipe:1'],stdout=subprocess.PIPE)
            writer=start(encode,stdin=subprocess.PIPE)
            with decoder.stdout,writer.stdin:
                for i in range(count):
                    data=decoder.stdout.read(frame_bytes)
                    if len(data)!=frame_bytes: raise BeautyError("O vídeo terminou antes do quadro esperado.")
                    frame=np.frombuffer(data,np.uint8).reshape(h*3//2,w).copy()
                    boxes=locator.locate(frame[:h])
                    if boxes: processed+=1
                    if smooth_skin(frame,w,h,boxes,strength,effects): modified+=1
                    writer.stdin.write(memoryview(frame))
                    if i%16==0:
                        progress(int(95*(i+1)/count),f'Maquiagem facial · quadro {i+1} de {count}')
                        if output.exists(): peak=max(peak,output.stat().st_blocks*512)
                if decoder.stdout.read(1) or decoder.wait()!=0: raise BeautyError("A decodificação não correspondeu ao vídeo.")
            if writer.wait()!=0: raise BeautyError("O vídeo não pôde ser finalizado com o áudio original.")
        if not modified and not intermediate: raise BeautyError("Nenhum rosto recebeu os efeitos selecionados neste vídeo.")
        peak=max(peak,output.stat().st_blocks*512)
        return dict(frames=count,detectedFrames=processed,modifiedFrames=modified,outputBytes=output.stat().st_size,
                    outputPeakAllocatedBytes=peak,rawScratchBytes=0)
    except BaseException:
        output.unlink(missing_ok=True)
        raise
