#@title ② Hazır iş akışları (ComfyUI'de sol menü → İş akışları → Görsel)
#@markdown Eksik olanları Drive'daki `ComfyUI/user/default/workflows/Görsel/` klasörüne yazar. **Senin değiştirdiğin dosyaların üzerine yazmaz.**
#@markdown Bir iş akışını fabrika ayarına döndürmek için dosyayı silip bu hücreyi tekrar çalıştır.
import json, shutil, pathlib, urllib.request

WF_DIR = SHARED / 'user' / 'default' / 'workflows' / 'Görsel'
WF_DIR.mkdir(parents=True, exist_ok=True)
import comfyui_workflow_templates_json as _tj
TPL = pathlib.Path(_tj.__file__).parent / 'templates'
OI = json.load(urllib.request.urlopen('http://127.0.0.1:8188/object_info'))

# Örnek girdiler (Qwen 2.1 ile üretildi), ilk açılışta iş akışları hata vermesin diye
for name in ('ornek_manken.png', 'ornek_ceket.png'):
    src = pathlib.Path('/content/setup') / name
    if src.is_file() and not (SHARED / 'input' / name).exists():
        shutil.copy(src, SHARED / 'input' / name)

def _note(text, pos=(-480, 0), size=(440, 320)):
    return {'type': 'MarkdownNote', 'pos': list(pos), 'size': list(size), 'flags': {}, 'mode': 0,
            'inputs': [], 'outputs': [], 'properties': {}, 'widgets_values': [text], 'color': '#432', 'bgcolor': '#653'}

def _walk(wf):
    yield from wf.get('nodes', [])
    for sg in wf.get('definitions', {}).get('subgraphs', []):
        yield from sg.get('nodes', [])

def from_template(tpl, note, images=(), lora_on=False):
    wf = json.loads((TPL / f'{tpl}.json').read_text(encoding='utf-8'))
    loads = [n for n in wf['nodes'] if n['type'] == 'LoadImage']
    for i, n in enumerate(loads):
        n['widgets_values'][0] = images[min(i, len(images) - 1)] if images else n['widgets_values'][0]
    if lora_on:
        for n in _walk(wf):
            if n['type'] == 'PrimitiveBoolean' and 'lora' in (n.get('title') or '').lower():
                n['widgets_values'][0] = True
    nid = max(n['id'] for n in wf['nodes']) + 1
    xs = [n['pos'][0] for n in wf['nodes']]; ys = [n['pos'][1] for n in wf['nodes']]
    nn = _note(note, pos=(min(xs) - 480, min(ys))); nn['id'] = nid
    wf['nodes'].append(nn); wf['last_node_id'] = max(wf.get('last_node_id', 0), nid)
    return wf

WIDGET_TYPES = {'INT', 'FLOAT', 'STRING', 'BOOLEAN', 'COMBO'}
def api_to_ui(prompt, note, titles=None):
    """API biçimindeki grafiği ComfyUI arayüz biçimine çevirir (düzen: soldan sağa katmanlar)."""
    ids = {k: i + 1 for i, k in enumerate(prompt)}
    depth = {}
    def d(k):
        if k not in depth:
            ups = [v[0] for v in prompt[k]['inputs'].values() if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str)]
            depth[k] = 1 + max((d(u) for u in ups), default=-1)
        return depth[k]
    for k in prompt: d(k)
    nodes, links, col_y = {}, [], {}
    for k, node in prompt.items():
        info = OI[node['class_type']]
        spec = list(info['input'].get('required', {}).items()) + list(info['input'].get('optional', {}).items())
        inputs, widgets = [], []
        for name, s in spec:
            typ = s[0]; opts = s[1] if len(s) > 1 and isinstance(s[1], dict) else {}
            is_widget = isinstance(typ, list) or typ in WIDGET_TYPES
            val = node['inputs'].get(name)
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str):
                inputs.append({'name': name, 'type': '*' if isinstance(typ, list) else typ, 'link': None, '_src': val,
                               **({'widget': {'name': name}} if is_widget else {})})
                if is_widget: widgets.append(opts.get('default'))
            elif is_widget:
                widgets.append(val if val is not None else opts.get('default'))
            else:
                inputs.append({'name': name, 'type': typ, 'link': None})
            if is_widget and typ == 'INT' and (opts.get('control_after_generate') or name in ('seed', 'noise_seed')):
                widgets.append('randomize')
            if node['class_type'] == 'LoadImage' and name == 'image':
                widgets.append('image')
        outs = [{'name': n, 'type': t, 'links': []} for n, t in zip(info.get('output_name', info['output']), info['output'])]
        dep = depth[k]; y = col_y.get(dep, 0)
        h = 60 + 26 * (len(widgets) + len(inputs)) + (300 if node['class_type'] in ('SaveImage', 'LoadImage', 'PreviewImage') else 0)
        col_y[dep] = y + h + 40
        nodes[k] = {'id': ids[k], 'type': node['class_type'], 'pos': [dep * 380, y], 'size': [340, h], 'flags': {}, 'order': dep,
                    'mode': 0, 'inputs': inputs, 'outputs': outs, 'properties': {'Node name for S&R': node['class_type']},
                    'widgets_values': widgets}
        if titles and k in titles: nodes[k]['title'] = titles[k]
    lid = 0
    for k, n in nodes.items():
        for slot, inp in enumerate(n['inputs']):
            src = inp.pop('_src', None)
            if src:
                lid += 1; o = nodes[src[0]]
                links.append([lid, o['id'], src[1], n['id'], slot, o['outputs'][src[1]]['type']])
                inp['link'] = lid; o['outputs'][src[1]]['links'].append(lid)
                if inp['type'] == '*': inp['type'] = o['outputs'][src[1]]['type']
    nl = list(nodes.values())
    nn = _note(note); nn['id'] = len(nl) + 1; nl.append(nn)
    return {'last_node_id': len(nl), 'last_link_id': lid, 'nodes': nl, 'links': links, 'groups': [], 'config': {}, 'extra': {}, 'version': 0.4}

# ---- API grafikleri (testte kullanılan, çalıştığı ölçülen ayarlar)
def g2512(prompt, init_image=None, denoise=1.0, w=1328, h=1328):
    p = {'unet': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'qwen_image_2512_fp8_e4m3fn.safetensors', 'weight_dtype': 'default'}},
         'lora': {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': ['unet', 0], 'lora_name': 'Qwen-Image-2512-Lightning-4steps-V1.0-fp32.safetensors', 'strength_model': 1.0}},
         'ms': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': ['lora', 0], 'shift': 3.1}},
         'clip': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen_2.5_vl_7b_fp8_scaled.safetensors', 'type': 'qwen_image', 'device': 'default'}},
         'vae': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'qwen_image_vae.safetensors'}},
         'pos': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['clip', 0], 'text': prompt}},
         'neg': {'class_type': 'ConditioningZeroOut', 'inputs': {'conditioning': ['pos', 0]}}}
    if init_image:
        p['load'] = {'class_type': 'LoadImage', 'inputs': {'image': init_image}}
        p['scale'] = {'class_type': 'ImageScaleToTotalPixels', 'inputs': {'image': ['load', 0], 'upscale_method': 'lanczos', 'megapixels': 1.6, 'resolution_steps': 16}}
        p['lat'] = {'class_type': 'VAEEncode', 'inputs': {'pixels': ['scale', 0], 'vae': ['vae', 0]}}
    else:
        p['lat'] = {'class_type': 'EmptySD3LatentImage', 'inputs': {'width': w, 'height': h, 'batch_size': 1}}
    p['ks'] = {'class_type': 'KSampler', 'inputs': {'model': ['ms', 0], 'positive': ['pos', 0], 'negative': ['neg', 0], 'latent_image': ['lat', 0],
               'seed': 42, 'steps': 4, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': denoise}}
    p['dec'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['ks', 0], 'vae': ['vae', 0]}}
    p['save'] = {'class_type': 'SaveImage', 'inputs': {'images': ['dec', 0], 'filename_prefix': 'Gorsel/2512_i2i'}}
    return p

def g2511(prompt, images, extra_lora=None, prefix='Gorsel/2511'):
    p = {'unet': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'qwen_image_edit_2511_fp8mixed.safetensors', 'weight_dtype': 'default'}},
         'lora': {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': ['unet', 0], 'lora_name': 'Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors', 'strength_model': 1.0}}}
    m = ['lora', 0]
    if extra_lora:
        p['lora2'] = {'class_type': 'LoraLoaderModelOnly', 'inputs': {'model': m, 'lora_name': extra_lora, 'strength_model': 1.0}}; m = ['lora2', 0]
    p.update({'ms': {'class_type': 'ModelSamplingAuraFlow', 'inputs': {'model': m, 'shift': 3.1}},
              'norm': {'class_type': 'CFGNorm', 'inputs': {'model': ['ms', 0], 'strength': 1.0}},
              'clip': {'class_type': 'CLIPLoader', 'inputs': {'clip_name': 'qwen_2.5_vl_7b_fp8_scaled.safetensors', 'type': 'qwen_image', 'device': 'default'}},
              'vae': {'class_type': 'VAELoader', 'inputs': {'vae_name': 'qwen_image_vae.safetensors'}}})
    pos = {'clip': ['clip', 0], 'prompt': prompt, 'vae': ['vae', 0]}; neg = {'clip': ['clip', 0], 'prompt': '', 'vae': ['vae', 0]}
    for i, name in enumerate(images):
        p[f'load{i}'] = {'class_type': 'LoadImage', 'inputs': {'image': name}}
        p[f'scale{i}'] = {'class_type': 'ImageScaleToTotalPixels', 'inputs': {'image': [f'load{i}', 0], 'upscale_method': 'lanczos', 'megapixels': 1.0, 'resolution_steps': 16}}
        pos[f'image{i+1}'] = [f'scale{i}', 0]; neg[f'image{i+1}'] = [f'scale{i}', 0]
    p.update({'pos': {'class_type': 'TextEncodeQwenImageEditPlus', 'inputs': pos},
              'neg': {'class_type': 'TextEncodeQwenImageEditPlus', 'inputs': neg},
              'posm': {'class_type': 'FluxKontextMultiReferenceLatentMethod', 'inputs': {'conditioning': ['pos', 0], 'reference_latents_method': 'index_timestep_zero'}},
              'negm': {'class_type': 'FluxKontextMultiReferenceLatentMethod', 'inputs': {'conditioning': ['neg', 0], 'reference_latents_method': 'index_timestep_zero'}},
              'lat': {'class_type': 'VAEEncode', 'inputs': {'pixels': ['scale0', 0], 'vae': ['vae', 0]}},
              'ks': {'class_type': 'KSampler', 'inputs': {'model': ['norm', 0], 'positive': ['posm', 0], 'negative': ['negm', 0], 'latent_image': ['lat', 0],
                     'seed': 42, 'steps': 4, 'cfg': 1.0, 'sampler_name': 'euler', 'scheduler': 'simple', 'denoise': 1.0}},
              'dec': {'class_type': 'VAEDecode', 'inputs': {'samples': ['ks', 0], 'vae': ['vae', 0]}},
              'save': {'class_type': 'SaveImage', 'inputs': {'images': ['dec', 0], 'filename_prefix': prefix}}})
    return p

def gfashn(person, garment):
    return {'loader': {'class_type': 'FashnVtonLoader', 'inputs': {'model': 'fashn-ai/fashn-vton-1.5'}},
            'person': {'class_type': 'LoadImage', 'inputs': {'image': person}},
            'garment': {'class_type': 'LoadImage', 'inputs': {'image': garment}},
            'vton': {'class_type': 'FashnVtonInference', 'inputs': {'pipeline': ['loader', 0], 'person_image': ['person', 0], 'garment_image': ['garment', 0],
                     'garment_photo_type': 'flat-lay', 'category': 'tops', 'skip_cfg_last_n_steps': 1, 'segmentation_free': True, 'steps': 30, 'cfg': 1.5,
                     'seed': 42, 'keep_model_loaded': True, 'pose_source': 'auto', 'parser_backend': 'fashn_human_parser'}},
            'save': {'class_type': 'SaveImage', 'inputs': {'images': ['vton', 0], 'filename_prefix': 'Gorsel/fashn'}}}

M, G = 'ornek_manken.png', 'ornek_ceket.png'
TRYON = ('The woman in image 1 is now wearing the red quilted bomber jacket from image 2 over her white t-shirt. '
         'Keep her face, hair, pose, jeans, sneakers and the grey background exactly the same.')
WORKFLOWS = {
 '01 Qwen 2.1 Turbo - Metinden Görsel (hızlı).json': lambda: from_template('image_qwen_image_2_1_turbo_t2i',
    '## Qwen 2.1 Turbo · metinden görsel\n8 adım, L4\'te ~8 sn. **Türkçe yazı** için en iyi seçenek (İ, Ş, Ğ doğru çıkar).\n\n'
    '- Prompt\'u ortadaki büyük kutuya yaz. İngilizce açıklama + tırnak içinde Türkçe yazı en iyi sonucu verir.\n'
    '- Küçük punto yazılarda hata olabilir; önemli yazıları büyük ve kısa tut.\n- Prompt geliştirici (switch) varsayılan kapalı; açarsan daha uzun sürer.\n\n'
    '⚠️ Lisans: Qwen-Image-2.1 yalnız araştırma/kişisel kullanım.'),
 '02 Qwen 2.1 Turbo - Görsel Düzenleme (hızlı).json': lambda: from_template('image_qwen_image_2_1_turbo_image_edit',
    '## Qwen 2.1 Turbo · görsel düzenleme\nGörseli yükle, ne değişsin yaz: "arka planı Galata Kulesi\'nin olduğu bir sokak yap, kadını aynı bırak" gibi.\n\n'
    '- Birden fazla referans görsel bağlayabilirsin.\n- Neyin **aynı kalacağını** da yazmak sonucu iyileştirir.\n\n⚠️ Lisans: yalnız araştırma/kişisel kullanım.', images=[M]),
 '03 Qwen 2.1 - Metinden Görsel (kaliteli).json': lambda: from_template('image_qwen_image_2_1_t2i',
    '## Qwen 2.1 · metinden görsel (kaliteli)\n25 adım, L4\'te ~21 sn. Turbo\'dan daha detaylı.\n\n⚠️ Lisans: yalnız araştırma/kişisel kullanım.'),
 '04 Qwen 2.1 - Görsel Düzenleme (kaliteli).json': lambda: from_template('image_qwen_image_2_1_image_edit',
    '## Qwen 2.1 · görsel düzenleme (kaliteli)\n25 adım. Turbo düzenleme yetmediğinde bunu kullan.\n\n⚠️ Lisans: yalnız araştırma/kişisel kullanım.', images=[M]),
 '05 Qwen 2.1 - Arka Plan Silme (şeffaf PNG).json': lambda: from_template('image_qwen_image_2_1_background_removal',
    '## Arka plan silme · şeffaf PNG (RGBA)\nGörseli yükle, çalıştır. Çıktı gerçek alfa kanallı PNG olarak kaydedilir (ürün fotoğrafı, logo, sticker).\n\n⚠️ Lisans: yalnız araştırma/kişisel kullanım.', images=[G]),
 '06 Qwen 2512 - Metinden Görsel (4 adım).json': lambda: from_template('image_qwen_Image_2512',
    '## Qwen-Image-2512 · metinden görsel\nLightning LoRA açık: 4 adım, L4\'te ~14 sn. **Ticari kullanım serbest (Apache 2.0).**\n\n'
    '- En yüksek kalite için "Enable 4 Steps LoRA?" kutusunu kapat (50 adım, ~3 dk).\n- Türkçe yazıda 2.1 daha başarılı; yazı önemliyse 01\'i kullan.', lora_on=True),
 '07 Qwen 2512 - Metinden Görsel (2 adım, en hızlı).json': lambda: from_template('image_qwen_image_2512_with_2steps_lora',
    '## Qwen-Image-2512 · 2 adım (Wuli Turbo LoRA)\nEn hızlı taslak üretimi. Fikir denemek için kullan, sonra 06 ile kaliteli üret. Apache 2.0.'),
 '08 Qwen Edit 2511 - Görsel Düzenleme.json': lambda: from_template('image_qwen_image_edit_2511',
    '## Qwen-Image-Edit-2511 · düzenleme\nLightning açık: 4 adım, ~25 sn. **Ticari kullanım serbest (Apache 2.0).** 3 görsele kadar referans alır.\n\n'
    '- Prompt\'ta görsellere "image 1", "image 2" diye seslen.\n- Kalite için "Enable 4steps LoRA?" kapat (40 adım).', images=[M, G], lora_on=True),
 '09 Qwen 2512 - Görselden Görsel.json': lambda: api_to_ui(g2512(
    'Oil painting in the style of impressionism, thick visible brush strokes, a young woman in a white t-shirt and jeans standing in a studio',
    init_image=M, denoise=0.75),
    '## Qwen-Image-2512 · görselden görsel\nYüklediğin görselin kompozisyonunu koruyup prompt\'a göre yeniden çizer.\n\n'
    '- **KSampler → denoise**: 0.5 = görsele çok yakın, 0.75 = dengeli, 0.9 = büyük değişim.\n- 4 adım Lightning, ~15 sn. Apache 2.0.'),
 '10 Moda - Qwen 2511 Kıyafet Giydirme.json': lambda: api_to_ui(g2511(TRYON, [M, G], prefix='Gorsel/giydirme'),
    '## Moda · Qwen 2511 ile kıyafet giydirme\n**image 1 = manken**, **image 2 = kıyafet**. Prompt\'ta kıyafeti tarif et ve neyin aynı kalacağını yaz.\n\n'
    '- Birden fazla parça için 3. LoadImage ekleyip image3\'e bağla.\n- ~26 sn. Apache 2.0.\n- Prompt gerektirmeyen giydirme için 12 numaralı FASHN akışını kullan.'),
 '11 Moda - Qwen 2511 Kıyafeti Çıkar (ürün görseli).json': lambda: api_to_ui(g2511(
    'Extract the outfit of the person and show it as a clean flat-lay product image on a white background', [M],
    extra_lora='QIE-2511-Extract-Outfit-4200.safetensors', prefix='Gorsel/kiyafet_cikar'),
    '## Moda · kıyafeti çıkar\nManken fotoğrafındaki kıyafeti beyaz zeminde ürün görseline çevirir (Extract-Outfit LoRA). ~25 sn. Apache 2.0.'),
 '12 Moda - FASHN VTON Giydirme (promptsuz).json': lambda: api_to_ui(gfashn(M, G),
    '## Moda · FASHN VTON v1.5\nPrompt yok: manken + kıyafet görseli ver, çalıştır. ~28 sn. Apache 2.0.\n\n'
    '- **category**: tops (üst), bottoms (alt), one-pieces (elbise/tulum)\n- **garment_photo_type**: flat-lay (ürün fotoğrafı) veya model (kıyafet birinin üstündeyse)\n'
    '- **steps**: 20 hızlı · 30 dengeli · 50 kaliteli'),
}
made = 0
for name, build in WORKFLOWS.items():
    f = WF_DIR / name
    if f.exists():
        continue
    try:
        f.write_text(json.dumps(build(), ensure_ascii=False, indent=1), encoding='utf-8'); made += 1
    except Exception as e:
        print('⚠️', name, type(e).__name__, e)
print(f'✅ İş akışları hazır: {made} yeni, toplam {len(list(WF_DIR.glob("*.json")))} → ComfyUI sol menü → İş akışları → Görsel')
