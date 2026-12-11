#@title ① H3 eklentileri + H3 Toybox (eklentiler Drive'daki ortak klasöre kurulur)
if shutil.disk_usage('/content').free < 72 * 2**30:
    raise RuntimeError("Diskte 72 GiB'den az boş yer var, ~60 GB model sığmaz. Çalışma zamanını silip yeniden bağlan.")
# İş akışlarının kullandığı üç eklenti grubu (PyTorch'a dokunmazlar)
NODES = {
    'minimax-h3-audio-t8': 'https://github.com/T8mars/comfyui-minimax-h3-audio-T8',             # Anlam köprüsü (Semantic Bridge)
    'comfyui-SelfLift': 'https://github.com/facok/comfyui-SelfLift',                           # düşük çözünürlük → latent büyütme → yüksek çözünürlük
    'ComfyUI-H3-Motion-Context': 'https://github.com/NikoDemon80/ComfyUI-H3-Motion-Context',   # videoyu uzatma
}
for name, url in NODES.items():
    clone(url, cn / name)
# Yönetmen Skill'i yalnız metin dosyalarıdır: custom_nodes dışına konur, node olarak yüklenmez
clone('https://github.com/T8mars/comfyui-minimax-h3-prompt-enhancer-T8', '/content/t8-enhancer')
# H3 Toybox
clone('https://github.com/dseditor/minimax-h3-colab.git', '/content/minimax-h3-colab')
APP = Path('/content/minimax-h3-colab/toybox')
print('Eklenti bağımlılıkları kuruluyor…'); install_node_requirements()
print('ffmpeg:', shutil.which('ffmpeg') or 'yok (video uzatma çalışmaz)')
print('✅ Video eklentileri hazır')
