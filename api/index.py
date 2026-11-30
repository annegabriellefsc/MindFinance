# Ponto de entrada no Vercel.
# O Vercel procura, neste arquivo, uma variável chamada "app" no formato WSGI.
# A função app do app.py monta o pedido e usa a mesma classe Handler do servidor local.
# Todas as rotas /api/... chegam aqui (veja o vercel.json); as páginas do site
# (HTML, CSS, JS e imagens) o Vercel entrega sozinho.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as mindfinance  # noqa: E402

app = mindfinance.app
