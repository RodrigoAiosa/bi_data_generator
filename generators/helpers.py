"""
generators/helpers.py
Funções utilitárias compartilhadas por todos os geradores de dados.
"""

import io
import zipfile
from datetime import date, timedelta

import numpy as np
import pandas as pd

rng = np.random.default_rng()


# ── Validação defensiva de parâmetros ────────────────────────────────────────
def validar_parametros_geracao(n: int, start: date, end: date) -> None:
    """
    Valida os parâmetros básicos que todo gerador de setor recebe (n, start, end).

    QA-003: chamado diretamente (fora do fluxo normal da UI, que já impede
    esses casos via o slider com mínimo 100 e a checagem `data_fim <= data_inicio`
    em app.py), n<=0 ou start>=end causavam exceções técnicas e pouco claras
    vindas do NumPy/pandas (ex.: "ValueError: negative dimensions are not
    allowed" ou "ValueError: high <= 0"). Esta função dá uma mensagem de erro
    clara e específica assim que o parâmetro inválido chega, antes de qualquer
    processamento.
    """
    if n <= 0:
        raise ValueError(
            f"O volume de linhas (n) precisa ser maior que zero. Recebido: {n}."
        )
    if start >= end:
        raise ValueError(
            f"A data inicial ({start}) precisa ser anterior à data final ({end})."
        )


# ── IDs sequenciais ──────────────────────────────────────────────────────────
def new_ids(n: int, prefix: str = "") -> list[int]:
    return list(range(1, n + 1))


# ── dCalendario (idioma dinâmico) ────────────────────────────────────────────
def dcalendario(start: date, end: date, mes_inicio_fiscal: int | None = None) -> pd.DataFrame:
    """Gera dCalendario compatível com Power Query, no idioma atual.

    mes_inicio_fiscal: mês (1-12) em que o ano fiscal começa. Quando não
    informado, usa a configuração global do usuário (config.get_mes_fiscal,
    default 1 = Janeiro, ou seja, ano fiscal = ano civil) — mesmo padrão do
    idioma dinâmico logo abaixo, pra não precisar mudar a assinatura de
    chamada de `dcalendario(start, end)` nos ~200 geradores de setor.
    """
    try:
        from i18n import get_lang, MESES
        lang = get_lang()
        meses = MESES[lang]
    except Exception:
        meses = {1:"Jan",2:"Fev",3:"Mar",4:"Abr",5:"Mai",6:"Jun",
                 7:"Jul",8:"Ago",9:"Set",10:"Out",11:"Nov",12:"Dez"}

    if mes_inicio_fiscal is None:
        try:
            from config import get_mes_fiscal
            mes_inicio_fiscal = get_mes_fiscal()
        except Exception:
            mes_inicio_fiscal = 1

    days = pd.date_range(start=start, end=end, freq="D")
    df = pd.DataFrame({"Data": days})
    df["Ano"]     = df["Data"].dt.year
    df["Mes"]     = df["Data"].dt.month
    df["MesAno"]  = df["Mes"].map(meses) + "/" + df["Ano"].astype(str).str[-2:]
    df["IdMesAno"] = df["Ano"] * 100 + df["Mes"]

    # Semana ISO 8601: AnoSemanaISO pode divergir do ano civil na virada do
    # ano (ex.: 31/12/2029 cai na semana 1 de 2030 pelo padrão ISO), por
    # isso IdSemanaISO usa o par (AnoSemanaISO, SemanaISO), não Ano/SemanaISO.
    iso = df["Data"].dt.isocalendar()
    df["SemanaISO"]    = iso["week"].astype("int64")
    df["AnoSemanaISO"] = iso["year"].astype("int64")
    df["IdSemanaISO"]  = df["AnoSemanaISO"] * 100 + df["SemanaISO"]

    # Ano fiscal: rotulado pelo ano civil em que o exercício COMEÇA (ex.:
    # início em Abril -> Jan-Mar/2024 pertence ao AnoFiscal 2023, Abr/2024
    # em diante já é AnoFiscal 2024). Com mes_inicio_fiscal=1 (default),
    # AnoFiscal/MesFiscal/TrimestreFiscal ficam idênticos a Ano/Mes/trimestre
    # civil — zero mudança de comportamento pra quem não mexe nessa opção.
    if mes_inicio_fiscal == 1:
        df["AnoFiscal"] = df["Ano"]
    else:
        df["AnoFiscal"] = df["Ano"] - (df["Mes"] < mes_inicio_fiscal).astype("int64")
    df["MesFiscal"] = (df["Mes"] - mes_inicio_fiscal) % 12 + 1
    df["TrimestreFiscal"] = (df["MesFiscal"] - 1) // 3 + 1

    df["Data"]    = df["Data"].dt.date
    return df


# ── Faker com pool (reduz custo de gerar dimensões grandes) ──────────────────
def fake_pool(fake, attr: str, n: int, pool_size: int = 500):
    """
    Gera n valores de `fake.<attr>()`, reaproveitando um pool menor via
    amostragem quando n é grande.

    Faker é Python puro e relativamente lento (milhares de chamadas/s, não
    mais que isso); chamar fake.nome()/fake.cpf()/fake.email() etc. uma vez
    por linha ficava lento nas dimensões maiores (ex.: até 5000 clientes, ou
    até n linhas inteiras nos setores sem limite de dimensão). Como os dados
    são sintéticos, repetir nome/cidade/e-mail entre linhas de uma dimensão
    não tem custo funcional — só precisa "parecer" dados reais.
    """
    if n <= pool_size:
        return [getattr(fake, attr)() for _ in range(n)]
    pool = [getattr(fake, attr)() for _ in range(pool_size)]
    return [pool[i] for i in rng.integers(0, pool_size, n)]


# ── Faker locale dinâmico ────────────────────────────────────────────────────
def get_faker():
    """Retorna instância do Faker no locale do idioma atual."""
    from faker import Faker
    try:
        from i18n import get_lang, FAKER_LOCALE
        locale = FAKER_LOCALE.get(get_lang(), "pt_BR")
    except Exception:
        locale = "pt_BR"
    fk = Faker(locale)
    if locale != "pt_BR":
        # Documentos brasileiros (CPF/CNPJ) não existem nos locales em inglês:
        # delega ao locale pt_BR para os geradores que dependem deles.
        br = Faker("pt_BR")
        for attr in ("cpf", "cnpj", "rg", "cep", "estado_sigla"):
            if not hasattr(fk, attr) and hasattr(br, attr):
                setattr(fk, attr, getattr(br, attr))
    return fk


# ── Datas aleatórias ─────────────────────────────────────────────────────────
def rand_dates(start: date, end: date, n: int) -> list[date]:
    delta = (end - start).days
    return [start + timedelta(days=int(d)) for d in rng.integers(0, delta + 1, n)]


# ── Exportação ZIP ───────────────────────────────────────────────────────────
def to_zip(tables: dict[str, "pd.DataFrame"], extra_files: dict[str, str] | None = None) -> bytes:
    """
    Empacota as tabelas (CSV) em um .zip.

    extra_files: dict opcional {nome_do_arquivo: conteudo_texto} para incluir
    arquivos adicionais no zip (ex.: {"model.tmdl": conteudo_tmdl}).
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for name, df in tables.items():
            csv_buf = io.StringIO()
            df.to_csv(csv_buf, index=False)
            zf.writestr(f"{name}.csv", csv_buf.getvalue())
        if extra_files:
            for filename, conteudo in extra_files.items():
                zf.writestr(filename, conteudo)
    return buf.getvalue()
