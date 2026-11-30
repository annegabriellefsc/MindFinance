# Ponto de entrada no Vercel.
# O Vercel procura, dentro da pasta api/, uma classe chamada "handler" no formato
# BaseHTTPRequestHandler. A nossa classe Handler do app.py já segue esse formato,
# então só reaproveitamos ela aqui. Todas as rotas /api/... chegam nesta função
# (veja o vercel.json); os arquivos do site (HTML, CSS, JS, imagens) o Vercel entrega sozinho.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import Handler as handler  # noqa: E402,F401
