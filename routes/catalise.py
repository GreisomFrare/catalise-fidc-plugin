from flask import Blueprint

bp = Blueprint("catalise", __name__, url_prefix="/api/catalise")

# Rotas implementadas nas fases seguintes:
# GET  /api/catalise/config
# POST /api/catalise/config
# GET  /api/catalise/titulos
# POST /api/catalise/titulos/elegibilidade
# POST /api/catalise/remessa/gerar
# POST /api/catalise/status/atualizar
# POST /api/catalise/baixa/enviar
# GET  /api/catalise/titulo/<empresa>/<duprec>
# GET  /api/catalise/logs
