"""
DDL das tabelas Oracle customizadas do plug-in Catálise.
Executado uma vez na inicialização do app — idempotente.
"""


def _table_exists(conn, table_name):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM ALL_TABLES WHERE TABLE_NAME = :t AND OWNER = 'VIASOFT'",
            t=table_name.upper(),
        )
        return cur.fetchone()[0] > 0


def _sequence_exists(conn, seq_name):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM ALL_SEQUENCES WHERE SEQUENCE_NAME = :s AND SEQUENCE_OWNER = 'VIASOFT'",
            s=seq_name.upper(),
        )
        return cur.fetchone()[0] > 0


def init_catalise_tables(conn):
    _create_config(conn)
    _create_titulo(conn)
    _create_log(conn)
    conn.commit()


def _create_config(conn):
    if _table_exists(conn, "PLUGGY_CATALISE_CONFIG"):
        return
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE VIASOFT.PLUGGY_CATALISE_CONFIG (
                ID                    NUMBER(10)    NOT NULL,
                ATIVA                 CHAR(1)       DEFAULT 'N',
                TOKEN                 VARCHAR2(500),
                URL_PRODUCAO          VARCHAR2(200),
                URL_HOMOLOGACAO       VARCHAR2(200),
                URL_STAGING           VARCHAR2(200),
                PERIODO_ELEGIBILIDADE NUMBER(5)     DEFAULT 10,
                CONSTRAINT PK_PLUGGY_CAT_CFG PRIMARY KEY (ID)
            )
        """)
        cur.execute("""
            INSERT INTO VIASOFT.PLUGGY_CATALISE_CONFIG (ID, ATIVA, PERIODO_ELEGIBILIDADE)
            VALUES (1, 'N', 10)
        """)


def _create_titulo(conn):
    if not _sequence_exists(conn, "SEQ_PLUGGY_CAT_TIT"):
        with conn.cursor() as cur:
            cur.execute("CREATE SEQUENCE VIASOFT.SEQ_PLUGGY_CAT_TIT START WITH 1 INCREMENT BY 1 NOCACHE")

    if _table_exists(conn, "PLUGGY_CATALISE_TITULO"):
        return
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE VIASOFT.PLUGGY_CATALISE_TITULO (
                ID              NUMBER(10)   NOT NULL,
                EMPRESA         VARCHAR2(10) NOT NULL,
                DUPREC          VARCHAR2(20) NOT NULL,
                UUID            VARCHAR2(100),
                ELEGIVEL        CHAR(1)      DEFAULT 'N',
                ENVIADO_REMESSA CHAR(1)      DEFAULT 'N',
                DATA_ENVIO      DATE,
                USUARIO_ENVIO   VARCHAR2(30),
                ID_REMESSA      VARCHAR2(500),
                STATUS_CATALISE VARCHAR2(30),
                DT_STATUS       DATE,
                CONSTRAINT PK_PLUGGY_CAT_TIT  PRIMARY KEY (ID),
                CONSTRAINT UQ_PLUGGY_CAT_TIT  UNIQUE (EMPRESA, DUPREC)
            )
        """)


def _create_log(conn):
    if not _sequence_exists(conn, "SEQ_PLUGGY_CAT_LOG"):
        with conn.cursor() as cur:
            cur.execute("CREATE SEQUENCE VIASOFT.SEQ_PLUGGY_CAT_LOG START WITH 1 INCREMENT BY 1 NOCACHE")

    if _table_exists(conn, "PLUGGY_CATALISE_LOG"):
        return
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE VIASOFT.PLUGGY_CATALISE_LOG (
                SEQ       NUMBER(10)    NOT NULL,
                COD_ERRO  VARCHAR2(20),
                DESC_ERRO VARCHAR2(2000),
                DT_HORA   TIMESTAMP     DEFAULT SYSTIMESTAMP,
                EMPRESA   VARCHAR2(10),
                DUPREC    VARCHAR2(20),
                ENDPOINT  VARCHAR2(200),
                CONSTRAINT PK_PLUGGY_CAT_LOG PRIMARY KEY (SEQ)
            )
        """)
