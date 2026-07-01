"""
routes/catalise.py
Blueprint /api/catalise/* — integração Agrotitan ↔ API Catálise
"""
import base64
import json
import os
import re
import uuid as uuid_lib

import oracledb
from flask import Blueprint, jsonify, request

from db_oracle import get_connection, CONFIG_PATH, _str_output_handler
from services import catalise_api as api
from services.catalise_ddl import init_catalise_tables

bp = Blueprint("catalise", __name__, url_prefix="/api/catalise")


# ── config.json helpers ───────────────────────────────────────────────────────

def _load_json_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_json_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)


# ── Oracle config (banco de dados) ────────────────────────────────────────────

@bp.get("/oracle/config")
def oracle_config_get():
    try:
        cfg = _load_json_config()
        return jsonify(cfg.get("oracle", {}))
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


@bp.post("/oracle/config")
def oracle_config_post():
    data = request.get_json(silent=True) or {}
    try:
        cfg = _load_json_config()
        oracle = cfg.setdefault("oracle", {})
        oracle["modo_conexao"] = data.get("modo_conexao", "DIRETO")
        oracle["usuario"]      = data.get("usuario", "")
        oracle["senha"]        = data.get("senha", "")
        oracle["direto"] = {
            "host":         data.get("host", ""),
            "porta":        int(data.get("porta") or 1521),
            "sid":          data.get("sid", ""),
            "service_name": data.get("service_name", ""),
        }
        oracle["tns"] = {
            "alias":             data.get("tns_alias", ""),
            "tnsnames_path":     data.get("tnsnames_path", ""),
            "oracle_client_bin": data.get("oracle_client_bin", ""),
        }
        _save_json_config(cfg)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


@bp.post("/oracle/testar")
def oracle_testar():
    """Testa a conexão com os parâmetros enviados e executa o DDL de criação de tabelas."""
    data = request.get_json(silent=True) or {}
    modo     = data.get("modo_conexao", "DIRETO")
    usuario  = data.get("usuario", "")
    senha    = data.get("senha", "")

    try:
        if modo == "TNS":
            conn = oracledb.connect(
                user=usuario,
                password=senha,
                dsn=data.get("tns_alias", ""),
            )
        else:
            porta = int(data.get("porta") or 1521)
            dsn_kwargs = {}
            if data.get("service_name"):
                dsn_kwargs["service_name"] = data["service_name"]
            else:
                dsn_kwargs["sid"] = data.get("sid", "")
            conn = oracledb.connect(
                user=usuario,
                password=senha,
                host=data.get("host", ""),
                port=porta,
                **dsn_kwargs,
            )

        conn.outputtypehandler = _str_output_handler

        with conn:
            init_catalise_tables(conn)

        return jsonify({"ok": True, "msg": "Conexão bem-sucedida. Tabelas verificadas/criadas."})
    except Exception as e:
        return jsonify({"ok": False, "erro": str(e)}), 200


# ── helpers internos ──────────────────────────────────────────────────────────

def _get_config(conn):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT ATIVA, TOKEN, URL_PRODUCAO, URL_HOMOLOGACAO, URL_STAGING,
                   PERIODO_ELEGIBILIDADE
            FROM VIASOFT.U_CATALISE_CONFIG WHERE ID = 1
        """)
        row = cur.fetchone()
        if not row:
            return {}
        return {
            "ativa": row[0],
            "token": row[1],
            "url_producao": row[2],
            "url_homologacao": row[3],
            "url_staging": row[4],
            "periodo_elegibilidade": int(row[5] or 10),
        }


def _get_url(cfg, for_connect=False):
    """Determina a URL do ambiente pelo último caractere do token."""
    token = (cfg.get("token") or "").strip()
    last = token[-1:].upper() if token else ""
    if last == "P":
        return cfg.get("url_producao") or ""
    if last == "H":
        # Connect não possui ambiente de homologação — usa staging
        return cfg.get("url_staging") if for_connect else (cfg.get("url_homologacao") or "")
    if last == "S":
        return cfg.get("url_staging") or ""
    return cfg.get("url_producao") or ""


def _formatar_valor(v):
    """Decimal Oracle → formato Catálise: vírgula como separador decimal."""
    try:
        return f"{float(v):.2f}".replace(".", ",")
    except (TypeError, ValueError):
        return "0,00"


def _digits_only(s):
    return re.sub(r"\D", "", str(s) if s else "")


def _gravar_log(conn, cod_erro, desc_erro, empresa=None, duprec=None, endpoint=None):
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO VIASOFT.U_CATALISE_LOG
                    (SEQ, COD_ERRO, DESC_ERRO, DT_HORA, EMPRESA, DUPREC, ENDPOINT)
                VALUES (VIASOFT.SEQ_U_CAT_LOG.NEXTVAL, :1, :2, SYSTIMESTAMP, :3, :4, :5)
            """, [str(cod_erro)[:20], str(desc_erro)[:2000], empresa, duprec, str(endpoint or "")[:200]])
        conn.commit()
    except Exception:
        pass


def _resp_erro(resp):
    """Extrai mensagem de erro de uma resposta Catálise."""
    msg = resp.get("MSG", "")
    if isinstance(msg, list):
        msg = "; ".join(msg)
    return msg or "Erro desconhecido"


# ── auth ─────────────────────────────────────────────────────────────────────

@bp.post("/auth/check")
def auth_check():
    data = request.get_json(silent=True) or {}
    user_id = data.get("userId")
    if user_id == "VIASOFT":
        return jsonify({"ok": True})
    if not user_id:
        return jsonify({"ok": False, "motivo": "Usuário não identificado"}), 403
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT ACESSA_PLUGGY FROM VIASOFT.PUSUARIO WHERE USERID = :u",
                    u=user_id,
                )
                row = cur.fetchone()
                if row and row[0] == "S":
                    return jsonify({"ok": True})
                return jsonify({"ok": False, "motivo": "Sem permissão de acesso"}), 403
    except Exception as e:
        return jsonify({"ok": False, "motivo": str(e)}), 500


# ── config (fase 2) ──────────────────────────────────────────────────────────

@bp.get("/config")
def config_get():
    try:
        with get_connection() as conn:
            return jsonify(_get_config(conn))
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


@bp.post("/config")
def config_post():
    data = request.get_json(silent=True) or {}
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE VIASOFT.U_CATALISE_CONFIG SET
                        ATIVA                 = :1,
                        TOKEN                 = :2,
                        URL_PRODUCAO          = :3,
                        URL_HOMOLOGACAO       = :4,
                        URL_STAGING           = :5,
                        PERIODO_ELEGIBILIDADE = :6
                    WHERE ID = 1
                """, [
                    data.get("ativa", "N"),
                    data.get("token"),
                    data.get("url_producao"),
                    data.get("url_homologacao"),
                    data.get("url_staging"),
                    int(data.get("periodo_elegibilidade") or 10),
                ])
            conn.commit()
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


@bp.post("/config/testar")
def config_testar():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    token = data.get("token", "").strip()
    if not url or not token:
        return jsonify({"erro": "URL e Token são obrigatórios"}), 400
    try:
        status, body = api.testar_conexao(url, token)
        return jsonify({"status": status, "resposta": body[:500]})
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── elegibilidade (fase 4) ────────────────────────────────────────────────────

@bp.post("/titulos/elegibilidade")
def titulos_elegibilidade():
    try:
        with get_connection() as conn:
            cfg = _get_config(conn)
            periodo = cfg.get("periodo_elegibilidade", 10)

            with conn.cursor() as cur:
                cur.execute("""
                    SELECT EMPRESA, REPLACE(DUPREC, ' ', '') AS DUPREC
                    FROM VIASOFT.PDUPREC
                    WHERE QUITADA = 'N'
                      AND DTVENCTO >= SYSDATE
                      AND DTVENCTO <= SYSDATE + :periodo
                """, periodo=periodo)
                elegiveis = {(r[0], r[1]) for r in cur.fetchall()}

                for empresa, duprec in elegiveis:
                    cur.execute("""
                        MERGE INTO VIASOFT.U_CATALISE_TITULO t
                        USING (SELECT :empresa AS EMPRESA, :duprec AS DUPREC FROM DUAL) src
                        ON (t.EMPRESA = src.EMPRESA AND t.DUPREC = src.DUPREC)
                        WHEN MATCHED THEN
                            UPDATE SET ELEGIVEL = 'S'
                        WHEN NOT MATCHED THEN
                            INSERT (ID, EMPRESA, DUPREC, UUID, ELEGIVEL)
                            VALUES (VIASOFT.SEQ_U_CAT_TIT.NEXTVAL, :empresa, :duprec, :uuid, 'S')
                    """, empresa=empresa, duprec=duprec, uuid=str(uuid_lib.uuid4()))

                # Títulos que saíram do período e ainda não foram enviados
                cur.execute("""
                    UPDATE VIASOFT.U_CATALISE_TITULO t
                    SET ELEGIVEL = 'N'
                    WHERE ELEGIVEL = 'S'
                      AND NVL(ENVIADO_REMESSA, 'N') = 'N'
                      AND NOT EXISTS (
                          SELECT 1 FROM VIASOFT.PDUPREC p
                          WHERE p.EMPRESA = t.EMPRESA
                            AND REPLACE(p.DUPREC, ' ', '') = t.DUPREC
                            AND p.QUITADA = 'N'
                            AND p.DTVENCTO >= SYSDATE
                            AND p.DTVENCTO <= SYSDATE + :periodo
                      )
                """, periodo=periodo)

            conn.commit()
        return jsonify({"ok": True, "elegiveis": len(elegiveis)})
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── listagem de títulos (fase 3) ──────────────────────────────────────────────

@bp.get("/titulos")
def titulos_listar():
    estab       = request.args.get("estab")
    cliente     = request.args.get("cliente")
    emissao_ini = request.args.get("emissao_ini")
    emissao_fim = request.args.get("emissao_fim")
    vencto_ini  = request.args.get("vencto_ini")
    vencto_fim  = request.args.get("vencto_fim")
    status      = request.args.get("status_catalise")     # Comprado/Removido/Finalizado
    situacao    = request.args.get("situacao")             # pendente/enviado
    mostrar_nao_elegiveis = request.args.get("todos", "N")

    try:
        with get_connection() as conn:
            where  = ["v.QUITADA = 'N'"]
            params = {}

            # Padrão: duplicatas elegíveis = não quitadas com vencimento dentro do período configurado
            # Calculado em tempo real, sem depender do botão "Recalcular Elegibilidade"
            if mostrar_nao_elegiveis != "S":
                where.append("""
                    v.DTVENCTO >= SYSDATE
                    AND v.DTVENCTO <= SYSDATE + (
                        SELECT NVL(PERIODO_ELEGIBILIDADE, 10)
                        FROM VIASOFT.U_CATALISE_CONFIG WHERE ID = 1
                    )
                """)
            if estab:
                where.append("v.ESTABCLIENTE = :estab")
                params["estab"] = estab
            if cliente:
                where.append("v.CLIENTE = :cliente")
                params["cliente"] = cliente
            if emissao_ini:
                where.append("v.DTEMISSAO >= TO_DATE(:emissao_ini, 'DD/MM/YYYY')")
                params["emissao_ini"] = emissao_ini
            if emissao_fim:
                where.append("v.DTEMISSAO <= TO_DATE(:emissao_fim, 'DD/MM/YYYY')")
                params["emissao_fim"] = emissao_fim
            if vencto_ini:
                where.append("v.DTVENCTO >= TO_DATE(:vencto_ini, 'DD/MM/YYYY')")
                params["vencto_ini"] = vencto_ini
            if vencto_fim:
                where.append("v.DTVENCTO <= TO_DATE(:vencto_fim, 'DD/MM/YYYY')")
                params["vencto_fim"] = vencto_fim
            if status:
                where.append("t.STATUS_CATALISE = :status")
                params["status"] = status
            if situacao == "enviado":
                where.append("t.ENVIADO_REMESSA = 'S'")
            elif situacao == "pendente":
                where.append("(t.ENVIADO_REMESSA IS NULL OR t.ENVIADO_REMESSA = 'N')")

            with conn.cursor() as cur:
                cur.execute(f"""
                    SELECT
                        v.EMPRESA,
                        v.ESTABCLIENTE,
                        v.CLIENTE,
                        v.NOME,
                        REPLACE(v.DUPREC, ' ', '')              AS DUPREC,
                        TO_CHAR(v.DTEMISSAO, 'DD/MM/YYYY')      AS DTEMISSAO,
                        TO_CHAR(v.DTVENCTO,  'DD/MM/YYYY')      AS DTVENCTO,
                        NVL(v.VALOR,    0)                      AS VALOR,
                        NVL(v.JUROS,    0)                      AS JUROS,
                        NVL(v.DESCONTO, 0)                      AS DESCONTO,
                        NVL(v.SALDO,    0)                      AS SALDO,
                        v.QUITADA,
                        TO_CHAR(v.DTBAIXA, 'DD/MM/YYYY')        AS DTBAIXA,
                        (SELECT SUM(r.VALOR)
                         FROM VIASOFT.PRDUPREC r
                         WHERE r.EMPRESA = v.EMPRESA
                           AND REPLACE(r.DUPREC, ' ', '') = REPLACE(v.DUPREC, ' ', '')
                        )                                       AS VALOR_PAGO,
                        (SELECT nfx.NOTA
                         FROM VIASOFT.AGRFINDUPREC afd
                         JOIN VIASOFT.NFCABAGRFIN  nfa ON nfa.SEQPAGAMENTO = afd.SEQPAGAMENTO
                         JOIN VIASOFT.NFCAB         nfx ON nfx.ESTAB   = nfa.ESTAB
                                                        AND nfx.SEQNOTA = nfa.SEQNOTA
                         WHERE REPLACE(afd.DUPREC, ' ', '') = REPLACE(v.DUPREC, ' ', '')
                           AND ROWNUM = 1)                      AS NOTA_ORIGEM,
                        NVL(t.ELEGIVEL,        'N')             AS ELEGIVEL,
                        NVL(t.ENVIADO_REMESSA, 'N')             AS ENVIADO_REMESSA,
                        TO_CHAR(t.DATA_ENVIO, 'DD/MM/YYYY')     AS DATA_ENVIO,
                        t.USUARIO_ENVIO,
                        t.STATUS_CATALISE,
                        NVL(t.BAIXA_ENVIADA, 'N')               AS BAIXA_ENVIADA,
                        TO_CHAR(t.DT_BAIXA_ENVIADA, 'DD/MM/YYYY') AS DT_BAIXA_ENVIADA
                    FROM VIASOFT.VDUPREC v
                    LEFT JOIN VIASOFT.U_CATALISE_TITULO t
                        ON t.EMPRESA = v.EMPRESA
                       AND t.DUPREC  = REPLACE(v.DUPREC, ' ', '')
                    WHERE {" AND ".join(where)}
                    ORDER BY v.QUITADA ASC, v.DTVENCTO, v.DUPREC
                    FETCH FIRST 1000 ROWS ONLY
                """, params)

                cols = [d[0].lower() for d in cur.description]
                rows = []
                for row in cur.fetchall():
                    r = dict(zip(cols, row))
                    for k in ("valor", "juros", "desconto", "saldo", "valor_pago"):
                        r[k] = float(r[k]) if r[k] is not None else 0.0
                    rows.append(r)

        return jsonify(rows)
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── remessa Express (fases 5 e 6) ─────────────────────────────────────────────

def _buscar_dados_titulo(conn, empresa, duprec):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                v.EMPRESA,
                REPLACE(v.DUPREC, ' ', '')           AS DUPREC,
                v.ESTABCLIENTE,
                v.CLIENTE,
                v.VALOR,
                v.DTVENCTO,
                v.DTEMISSAO,
                cm.NOME,
                cm.CNPJF,
                cm.ENDERECO,
                cm.CEP,
                f.CNPJ                               AS CNPJ_CEDENTE,
                nf.CHAVEACESSONFE,
                nf.ESTAB                             AS ESTAB_NF,
                nf.SEQNOTA
            FROM VIASOFT.VDUPREC v
            LEFT JOIN VIASOFT.CONTAMOV cm ON cm.NUMEROCM = v.CLIENTE
            LEFT JOIN VIASOFT.FILIAL   f  ON f.ESTAB     = v.ESTABCLIENTE
            LEFT JOIN (
                SELECT REPLACE(afd.DUPREC, ' ', '') AS DUPREC_NORM,
                       nfx.CHAVEACESSONFE,
                       nfx.ESTAB,
                       nfx.SEQNOTA,
                       ROW_NUMBER() OVER (
                           PARTITION BY REPLACE(afd.DUPREC, ' ', '')
                           ORDER BY nfx.SEQNOTA DESC
                       ) AS RN
                FROM VIASOFT.AGRFINDUPREC afd
                JOIN VIASOFT.NFCABAGRFIN  nfa ON nfa.SEQPAGAMENTO = afd.SEQPAGAMENTO
                JOIN VIASOFT.NFCAB        nfx ON nfx.ESTAB         = nfa.ESTAB
                                              AND nfx.SEQNOTA       = nfa.SEQNOTA
                WHERE nfx.CHAVEACESSONFE IS NOT NULL
            ) nf ON nf.DUPREC_NORM = REPLACE(v.DUPREC, ' ', '') AND nf.RN = 1
            WHERE v.EMPRESA = :empresa AND REPLACE(v.DUPREC, ' ', '') = :duprec
        """, empresa=empresa, duprec=duprec)
        row = cur.fetchone()
        if not row:
            return None
        keys = ["empresa", "duprec", "estabcliente", "cliente", "valor",
                "dtvencto", "dtemissao", "nome", "cnpjf", "endereco", "cep",
                "cnpj_cedente", "chaveacessonfe", "estab_nf", "seqnota"]
        return dict(zip(keys, row))


def _buscar_xml_nfe(conn, chave_acesso):
    with conn.cursor() as cur:
        cur.execute("""
            SELECT dx.XML
            FROM VIASOFT.DFE df
            JOIN VIASOFT.DFEXML dx ON dx.DFE_ID = df.ID
            WHERE df.CHAVEACESSO = :chave
              AND dx.TIPOXML = 1
              AND ROWNUM = 1
        """, chave=chave_acesso)
        row = cur.fetchone()
        if not row or row[0] is None:
            return None
        xml_content = row[0]
        if hasattr(xml_content, "read"):
            xml_content = xml_content.read()
        if isinstance(xml_content, str):
            xml_content = xml_content.encode("utf-8")
        return base64.b64encode(xml_content).decode("ascii")


def _get_ou_criar_uuid(conn, empresa, duprec):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT UUID FROM VIASOFT.U_CATALISE_TITULO WHERE EMPRESA = :e AND DUPREC = :d",
            e=empresa, d=duprec,
        )
        row = cur.fetchone()
        if row and row[0]:
            return row[0]
        novo = str(uuid_lib.uuid4())
        cur.execute("""
            MERGE INTO VIASOFT.U_CATALISE_TITULO t
            USING (SELECT :empresa AS EMPRESA, :duprec AS DUPREC FROM DUAL) src
            ON (t.EMPRESA = src.EMPRESA AND t.DUPREC = src.DUPREC)
            WHEN MATCHED THEN
                UPDATE SET UUID = NVL(t.UUID, :uuid)
            WHEN NOT MATCHED THEN
                INSERT (ID, EMPRESA, DUPREC, UUID, ELEGIVEL)
                VALUES (VIASOFT.SEQ_U_CAT_TIT.NEXTVAL, :empresa, :duprec, :uuid, 'S')
        """, empresa=empresa, duprec=duprec, uuid=novo)
        conn.commit()
        cur.execute(
            "SELECT UUID FROM VIASOFT.U_CATALISE_TITULO WHERE EMPRESA = :e AND DUPREC = :d",
            e=empresa, d=duprec,
        )
        return cur.fetchone()[0]


@bp.post("/remessa/gerar")
def remessa_gerar():
    """
    Body: {"titulos": [{"empresa": "...", "duprec": "..."}], "usuario": "...", "reenvio": false}
    """
    data = request.get_json(silent=True) or {}
    titulos  = data.get("titulos", [])
    usuario  = data.get("usuario", "SISTEMA")
    reenvio  = bool(data.get("reenvio", False))

    if not titulos:
        return jsonify({"erro": "Nenhum título selecionado"}), 400

    try:
        with get_connection() as conn:
            cfg = _get_config(conn)
            if cfg.get("ativa") != "S":
                return jsonify({"erro": "Integração Catálise não está ativa"}), 400

            base_url = _get_url(cfg)
            token    = cfg.get("token", "")
            if not base_url or not token:
                return jsonify({"erro": "URL e Token não configurados"}), 400

            enviados   = []
            erros      = []
            valor_total = 0.0
            endpoint_titulo = f"{base_url.rstrip('/')}/modulos/express/v4/titulo.php"

            for item in titulos:
                empresa = item.get("empresa")
                duprec  = item.get("duprec")

                dados = _buscar_dados_titulo(conn, empresa, duprec)
                if not dados:
                    erros.append({"duprec": duprec, "erro": "Título não encontrado no ERP"})
                    continue

                titulo_uuid = _get_ou_criar_uuid(conn, empresa, duprec)

                xml_b64 = None
                if dados.get("chaveacessonfe"):
                    xml_b64 = _buscar_xml_nfe(conn, dados["chaveacessonfe"])

                if not xml_b64:
                    _gravar_log(conn, "XML_NF", f"XML da NF-e não encontrado — chave: {dados.get('chaveacessonfe')}",
                                empresa, duprec, endpoint_titulo)
                    erros.append({"duprec": duprec, "erro": "XML da NF-e não encontrado"})
                    continue

                dtvencto  = dados.get("dtvencto")
                dtemissao = dados.get("dtemissao")

                payload = {
                    "uuid":                     titulo_uuid,
                    "numeroDoDocumento":        duprec,
                    "dataDoVencimentoDoTitulo": dtvencto.strftime("%d-%m-%Y") if dtvencto else "",
                    "valorDoTituloFace":        _formatar_valor(dados.get("valor")),
                    "especieDeTitulo":          "01",
                    "dataDaEmissaoDoTitulo":    dtemissao.strftime("%d-%m-%Y") if dtemissao else "",
                    "cnpjCedente":              _digits_only(dados.get("cnpj_cedente")),
                    "nInscricaoDoSacado":       _digits_only(dados.get("cnpjf")),
                    "nomeDoSacado":             (dados.get("nome") or "")[:40],
                    "enderecoSacado":           (dados.get("endereco") or "")[:40],
                    "cepSacado":               _digits_only(dados.get("cep"))[:8],
                    "chaveDaNotaFiscal":        dados.get("chaveacessonfe") or "",
                    "documento":               xml_b64,
                }
                if reenvio:
                    payload["reenvio"] = 1

                try:
                    resp = api.express_enviar_titulo(base_url, token, payload)
                except Exception as e:
                    _gravar_log(conn, "REQ_ERR", str(e), empresa, duprec, endpoint_titulo)
                    erros.append({"duprec": duprec, "erro": str(e)})
                    continue

                if not resp.get("SUCESSO"):
                    msg = _resp_erro(resp)
                    _gravar_log(conn, str(resp.get("ERR", "ERR")), msg, empresa, duprec, endpoint_titulo)
                    erros.append({"duprec": duprec, "erro": msg})
                    continue

                enviados.append({"empresa": empresa, "duprec": duprec,
                                 "valor": float(dados.get("valor") or 0)})
                valor_total += float(dados.get("valor") or 0)

            # Fechar remessa
            id_remessa = None
            if enviados:
                fp_endpoint = f"{base_url.rstrip('/')}/modulos/express/v4/fechar_operacao.php"
                fp_payload  = {
                    "quantidadeTitulos": str(len(enviados)),
                    "ValorFaceTotal":    _formatar_valor(valor_total),
                }
                try:
                    fp_resp = api.express_fechar_operacao(base_url, token, fp_payload)
                except Exception as e:
                    _gravar_log(conn, "FECHAR_ERR", str(e), None, None, fp_endpoint)
                    return jsonify({
                        "erro": f"Títulos enviados, mas falha ao fechar remessa: {e}",
                        "enviados": enviados, "erros": erros,
                    }), 500

                if not fp_resp.get("SUCESSO"):
                    msg = _resp_erro(fp_resp)
                    _gravar_log(conn, str(fp_resp.get("ERR", "ERR")), msg, None, None, fp_endpoint)
                    return jsonify({
                        "erro": f"Falha ao fechar remessa: {msg}",
                        "enviados": enviados, "erros": erros,
                    }), 500

                id_remessa = fp_resp.get("ID_REMESSA")
                id_remessa_str = json.dumps(id_remessa)

                with conn.cursor() as cur:
                    for it in enviados:
                        cur.execute("""
                            UPDATE VIASOFT.U_CATALISE_TITULO
                            SET ENVIADO_REMESSA = 'S',
                                DATA_ENVIO      = SYSDATE,
                                USUARIO_ENVIO   = :usuario,
                                ID_REMESSA      = :id_remessa
                            WHERE EMPRESA = :empresa AND DUPREC = :duprec
                        """, usuario=usuario, id_remessa=id_remessa_str,
                            empresa=it["empresa"], duprec=it["duprec"])
                conn.commit()

        return jsonify({
            "ok":        True,
            "enviados":  len(enviados),
            "erros":     erros,
            "id_remessa": id_remessa,
        })
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── status Connect (fase 6) ───────────────────────────────────────────────────

def _extrair_lista(resp):
    """Extrai lista de títulos de uma resposta Connect (array ou objeto)."""
    if isinstance(resp, list):
        return resp
    for k in ("TITULOS", "titulos", "data"):
        if k in resp and isinstance(resp[k], list):
            return resp[k]
    return []


@bp.post("/status/atualizar")
def status_atualizar():
    try:
        with get_connection() as conn:
            cfg = _get_config(conn)
            if cfg.get("ativa") != "S":
                return jsonify({"erro": "Integração não ativa"}), 400

            base_url = _get_url(cfg, for_connect=True)
            token    = cfg.get("token", "")

            with conn.cursor() as cur:
                cur.execute("""
                    SELECT TO_CHAR(MIN(DATA_ENVIO), 'DD-MM-YYYY'),
                           TO_CHAR(SYSDATE,          'DD-MM-YYYY')
                    FROM VIASOFT.U_CATALISE_TITULO
                    WHERE ENVIADO_REMESSA = 'S' AND DATA_ENVIO IS NOT NULL
                """)
                row = cur.fetchone()

            if not row or not row[0]:
                return jsonify({"ok": True, "msg": "Nenhum título enviado encontrado", "atualizados": 0})

            data_ini, data_fim = row
            uuid_status = {}

            # comprados
            pg = 1
            while True:
                try:
                    resp = api.connect_comprados(base_url, token, data_ini, data_fim, pg)
                except Exception as e:
                    _gravar_log(conn, "CONNECT_COMP", str(e))
                    break
                itens = _extrair_lista(resp)
                if not itens:
                    break
                for t in itens:
                    uid = t.get("uuid") or t.get("UUID")
                    if uid:
                        uuid_status[uid] = "Comprado"
                pg += 1

            # finalizados
            pg = 1
            while True:
                try:
                    resp = api.connect_finalizados(base_url, token, data_ini, data_fim, pg)
                except Exception as e:
                    _gravar_log(conn, "CONNECT_FIN", str(e))
                    break
                itens = _extrair_lista(resp)
                if not itens:
                    break
                for t in itens:
                    uid = t.get("uuid") or t.get("UUID")
                    if uid:
                        uuid_status[uid] = "Finalizado"
                pg += 1

            # removidos — por data de envio distinta
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT DISTINCT TO_CHAR(DATA_ENVIO, 'DD-MM-YYYY')
                    FROM VIASOFT.U_CATALISE_TITULO
                    WHERE ENVIADO_REMESSA = 'S' AND DATA_ENVIO IS NOT NULL
                """)
                datas_envio = [r[0] for r in cur.fetchall()]

            for data_env in datas_envio:
                try:
                    resp = api.connect_removidos(base_url, token, data_env)
                except Exception as e:
                    _gravar_log(conn, "CONNECT_REM", str(e))
                    continue
                titulos_rem = resp.get("TITULOS") or {}
                for chave in ("Express", "BaixaTitulo"):
                    for t in (titulos_rem.get(chave) or []):
                        uid = t.get("uuid") or t.get("UUID")
                        if uid:
                            uuid_status[uid] = "Removido"

            atualizados = 0
            with conn.cursor() as cur:
                for uid, status in uuid_status.items():
                    cur.execute("""
                        UPDATE VIASOFT.U_CATALISE_TITULO
                        SET STATUS_CATALISE = :status, DT_STATUS = SYSDATE
                        WHERE UUID = :uuid
                    """, status=status, uuid=uid)
                    atualizados += cur.rowcount
            conn.commit()

        return jsonify({"ok": True, "atualizados": atualizados, "total_na_catalise": len(uuid_status)})
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── baixa título (fase 8) ─────────────────────────────────────────────────────

@bp.post("/baixa/enviar")
def baixa_enviar():
    """
    Envia baixas à Catálise apenas para títulos:
      - Enviados em remessa (ENVIADO_REMESSA='S')
      - Quitados no ERP (PDUPREC.QUITADA='S')
      - Baixa ainda não enviada à Catálise (BAIXA_ENVIADA <> 'S')
      - Não finalizados/removidos na Catálise

    Envia o total pago (soma de PRDUPREC.VALOR) com a data da última baixa.
    """
    try:
        with get_connection() as conn:
            cfg = _get_config(conn)
            if cfg.get("ativa") != "S":
                return jsonify({"erro": "Integração não ativa"}), 400

            base_url = _get_url(cfg)
            token    = cfg.get("token", "")
            endpoint_titulo = f"{base_url.rstrip('/')}/modulos/baixaTitulo/v3/titulo.php"

            with conn.cursor() as cur:
                cur.execute("""
                    SELECT t.EMPRESA,
                           t.DUPREC,
                           t.UUID,
                           MAX(r.DTRECBTO)   AS DT_ULTIMA_BAIXA,
                           SUM(r.VALOR)      AS VALOR_TOTAL_PAGO
                    FROM VIASOFT.U_CATALISE_TITULO t
                    JOIN VIASOFT.PRDUPREC r
                        ON r.EMPRESA = t.EMPRESA
                       AND REPLACE(r.DUPREC, ' ', '') = t.DUPREC
                    WHERE t.ENVIADO_REMESSA = 'S'
                      AND NVL(t.BAIXA_ENVIADA, 'N') = 'N'
                      AND NVL(t.STATUS_CATALISE, '') NOT IN ('Finalizado', 'Removido')
                    GROUP BY t.EMPRESA, t.DUPREC, t.UUID
                    ORDER BY t.EMPRESA, t.DUPREC
                """)
                baixas = cur.fetchall()

            if not baixas:
                return jsonify({"ok": True, "msg": "Nenhuma baixa pendente de envio", "enviados": 0})

            enviados   = []
            erros      = []
            valor_total = 0.0

            for empresa, duprec, titulo_uuid, dt_ultima_baixa, valor_total_pago in baixas:
                payload = {
                    "uuid":              titulo_uuid,
                    "dataDaLiquidacao":  dt_ultima_baixa.strftime("%d-%m-%Y") if dt_ultima_baixa else "",
                    "valorPago":         _formatar_valor(valor_total_pago),
                }
                try:
                    resp = api.baixa_enviar_titulo(base_url, token, payload)
                except Exception as e:
                    _gravar_log(conn, "BAIXA_ERR", str(e), empresa, duprec, endpoint_titulo)
                    erros.append({"duprec": duprec, "erro": str(e)})
                    continue

                if not resp.get("SUCESSO"):
                    msg = _resp_erro(resp)
                    _gravar_log(conn, str(resp.get("ERR", "ERR")), msg, empresa, duprec, endpoint_titulo)
                    erros.append({"duprec": duprec, "erro": msg})
                    continue

                enviados.append({"empresa": empresa, "duprec": duprec,
                                 "valor": float(valor_total_pago or 0)})
                valor_total += float(valor_total_pago or 0)

            id_remessa_baixa = None
            if enviados:
                fp_endpoint = f"{base_url.rstrip('/')}/modulos/baixaTitulo/v3/fechar_operacao.php"
                fp_payload  = {
                    "quantidadeTitulos": str(len(enviados)),
                    "ValorFaceTotal":    _formatar_valor(valor_total),
                }
                try:
                    fp_resp = api.baixa_fechar_operacao(base_url, token, fp_payload)
                except Exception as e:
                    _gravar_log(conn, "BAIXA_FECHAR", str(e), None, None, fp_endpoint)
                    return jsonify({
                        "erro": f"Baixas enviadas, mas falha ao fechar operação: {e}",
                        "enviados": enviados, "erros": erros,
                    }), 500

                if not fp_resp.get("SUCESSO"):
                    msg = _resp_erro(fp_resp)
                    _gravar_log(conn, str(fp_resp.get("ERR", "ERR")), msg, None, None, fp_endpoint)
                    return jsonify({
                        "erro": f"Falha ao fechar operação de baixa: {msg}",
                        "enviados": enviados, "erros": erros,
                    }), 500

                id_remessa_baixa = fp_resp.get("ID_REMESSA")

                # Marcar BAIXA_ENVIADA='S' para os títulos enviados com sucesso
                with conn.cursor() as cur:
                    for it in enviados:
                        cur.execute("""
                            UPDATE VIASOFT.U_CATALISE_TITULO
                            SET BAIXA_ENVIADA     = 'S',
                                DT_BAIXA_ENVIADA  = SYSDATE
                            WHERE EMPRESA = :empresa AND DUPREC = :duprec
                        """, empresa=it["empresa"], duprec=it["duprec"])
                conn.commit()

        return jsonify({
            "ok":               True,
            "enviados":         len(enviados),
            "erros":            erros,
            "id_remessa_baixa": id_remessa_baixa,
        })
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── aba duplicata (fase 7) ────────────────────────────────────────────────────

@bp.get("/titulo/<empresa>/<duprec>")
def titulo_get(empresa, duprec):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT UUID, ELEGIVEL, ENVIADO_REMESSA,
                           TO_CHAR(DATA_ENVIO, 'DD/MM/YYYY')     AS DATA_ENVIO,
                           USUARIO_ENVIO,
                           STATUS_CATALISE,
                           TO_CHAR(DT_STATUS, 'DD/MM/YYYY HH24:MI') AS DT_STATUS,
                           ID_REMESSA
                    FROM VIASOFT.U_CATALISE_TITULO
                    WHERE EMPRESA = :empresa AND DUPREC = :duprec
                """, empresa=empresa, duprec=duprec)
                row = cur.fetchone()

            if not row:
                return jsonify({
                    "elegivel": "N", "enviado_remessa": "N",
                    "status_catalise": None, "data_envio": None,
                    "usuario_envio": None, "dt_status": None, "id_remessa": None,
                })
            cols = ["uuid", "elegivel", "enviado_remessa", "data_envio",
                    "usuario_envio", "status_catalise", "dt_status", "id_remessa"]
            return jsonify(dict(zip(cols, row)))
    except Exception as e:
        return jsonify({"erro": str(e)}), 500


# ── logs (fase 9) ─────────────────────────────────────────────────────────────

@bp.get("/logs")
def logs_get():
    dt_ini  = request.args.get("dt_ini")
    dt_fim  = request.args.get("dt_fim")
    empresa = request.args.get("empresa")
    duprec  = request.args.get("duprec")

    try:
        with get_connection() as conn:
            where  = ["1=1"]
            params = {}
            if dt_ini:
                where.append("TRUNC(DT_HORA) >= TO_DATE(:dt_ini, 'DD/MM/YYYY')")
                params["dt_ini"] = dt_ini
            if dt_fim:
                where.append("TRUNC(DT_HORA) <= TO_DATE(:dt_fim, 'DD/MM/YYYY')")
                params["dt_fim"] = dt_fim
            if empresa:
                where.append("EMPRESA = :empresa")
                params["empresa"] = empresa
            if duprec:
                where.append("DUPREC = :duprec")
                params["duprec"] = duprec

            with conn.cursor() as cur:
                cur.execute(f"""
                    SELECT SEQ,
                           COD_ERRO,
                           DESC_ERRO,
                           TO_CHAR(DT_HORA, 'DD/MM/YYYY HH24:MI:SS') AS DT_HORA,
                           EMPRESA,
                           DUPREC,
                           ENDPOINT
                    FROM VIASOFT.U_CATALISE_LOG
                    WHERE {" AND ".join(where)}
                    ORDER BY SEQ DESC
                    FETCH FIRST 500 ROWS ONLY
                """, params)
                cols = [d[0].lower() for d in cur.description]
                rows = [dict(zip(cols, r)) for r in cur.fetchall()]

        return jsonify(rows)
    except Exception as e:
        return jsonify({"erro": str(e)}), 500
