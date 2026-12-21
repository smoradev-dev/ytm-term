# ytm-term

Un mini YouTube Music para la terminal: buscas, encolas y escuchas, con la carátula
de la canción dibujada en la terminal y el reproductor teñido con su color.

Hecho con [Textual](https://textual.textualize.io/) (interfaz),
[yt-dlp](https://github.com/yt-dlp/yt-dlp) (búsqueda y audio) y
[libVLC](https://www.videolan.org/vlc/libvlc.html) (reproducción).

## Requisitos

- Python 3.10 o superior
- VLC (por la biblioteca `libvlc`)
- Node.js: yt-dlp lo usa para descifrar los enlaces de audio de YouTube
- Una terminal con color real (24 bits) para ver bien la carátula

En Debian/Ubuntu:

```bash
sudo apt install vlc nodejs python3-venv
```

## Instalación

```bash
git clone <url-de-este-repo> ytm-term
cd ytm-term
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./ytm
```

Para abrirlo desde cualquier carpeta con solo `ytm`:

```bash
ln -s "$PWD/ytm" ~/.local/bin/ytm
```

## Teclas

| Tecla | Acción |
| --- | --- |
| `/` | Buscar |
| `Enter` | Reproducir la fila elegida |
| `a` | Añadir a la cola |
| `d` | Quitar de la cola (en el panel Cola) |
| `espacio` | Pausa / continuar |
| `n` / `b` | Siguiente / anterior |
| `←` / `→` | Retroceder / adelantar 10 s |
| `+` / `-` | Volumen |
| `s` | Aleatorio |
| `r` | Repetir: no → todo → una |
| `Tab` | Cambiar de panel |
| `Ctrl+P` | Paleta de comandos (incluye cambiar de tema) |
| `q` | Salir |

También puedes usar el mouse: clic en una fila para reproducirla, en los botones,
o en la barra de progreso para saltar a ese momento.

## Archivos

- `ytm.py`: la aplicación Textual (paneles, cola, atajos)
- `widgets.py`: carátula en la terminal y barra de progreso clicable
- `backend.py`: búsqueda y enlaces de audio (yt-dlp), carátula y color de acento, reproductor VLC
- `ytm`: lanzador que usa el entorno virtual `.venv`

## Si deja de sonar

YouTube cambia a menudo y las versiones viejas de yt-dlp dejan de funcionar. Actualízalo:

```bash
.venv/bin/pip install -U "yt-dlp[default]"
```
