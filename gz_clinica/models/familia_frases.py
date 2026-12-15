# -*- coding: utf-8 -*-
"""As FRASES e as RECUSAS da família — o único lugar que as escreve (obra ARQ, F3, E1/E2;
`05_desenho_motor.md` §1.5, §1.6; REV-11).

Python puro, sem modelo e sem `_()` (os textos já são pt-BR; o `_()` fora de um método do Odoo 19
não acha o idioma e registra aviso). A função dona da REGRA devolve (ou levanta com) o CÓDIGO e pega o texto
daqui (`recusa`); nenhuma dona guarda frase própria. Assim a mesma recusa sai com o mesmo texto em
todo canal (backend, balcão, site, MCP), e o teste compara o código, não a frase.

Vocabulário: a palavra é "troca" (decisão do dono, `obra_fluxo/PEDIDOS.md`; o campo `trocas_max` e
o termo de adesão) — nunca "substituição".

O que ainda NÃO mora aqui (E1, "forma nova ao lado"): as frases de "o que vai acontecer" das ações
que o motor delega às prévias de hoje (`_gz_previa_saida`, `gz_mudar_titular_previa`,
`gz_previa_cancelamento`…) continuam nelas — cada ação tem UM dono de frase (a prévia de hoje) até
o canal migrar e a prévia antiga sair (E7). As frases novas do motor (multa por pessoa, consultas
de quem sai, o resultado) já nascem aqui.
"""
# ── textos que já existiam em outros arquivos e passaram a morar aqui (os antigos importam) ──
#: Q60 (correção 1 da obra 0512): a saída barrada (multa ou permanência do próprio vínculo)
TEXTO_EXCLUSAO_GESTOR = "%(n)s não sai agora: %(m)s. Procure o gestor da unidade."
#: a versão mudou entre a prévia e a gravação (era copiado em `gz_portal_recepcao/models/editar.py`)
TEXTO_MUDOU_CONTRATO = ("O contrato mudou desde que você abriu esta página (outra pessoa editou ou "
                        "o cadastro foi atualizado). Abra de novo e confira.")
#: a recusa neutra: igual para "não existe" e "não é seu" (era copiada no portal do `gz_clinica` e
#: no do balcão)
TEXTO_NAO_E_DEPENDENTE = "Esta pessoa não está entre os seus dependentes."
#: "Tirar do contrato" no titular (era de `_gz_previa_saida`, que importa daqui)
TEXTO_SAIDA_SO_DEPENDENTE = ("Só um dependente ativo sai por \"Tirar do contrato\". O titular "
                             "encerra o contrato da família por \"Cancelar contrato\".")
#: Q47: só adulto (os textos de `_gz_exigir_titular_adulto`)
TEXTO_SEM_NASCIMENTO = ("%(p)s está sem a data de nascimento no cadastro. Só adulto (18 anos ou "
                        "mais) pode %(acao)s: preencha a data de nascimento e tente de novo.")
TEXTO_MENOR_DE_18 = ("%(p)s tem %(a)s anos. Só adulto (18 anos ou mais, na data de hoje da "
                     "unidade) pode %(acao)s.")

#: código → texto (com os campos `%(...)s` que a dona preenche). Os códigos são o contrato com os
#: canais (o MCP e o site reagem ao código; o teste "mesma recusa em todo canal" compara o código).
RECUSAS = {
    "nao_encontrado": TEXTO_NAO_E_DEPENDENTE,
    "acao_desconhecida": "Ação desconhecida.",
    "nao_se_aplica": "\"%(acao)s\" não vale para esta linha do contrato.",
    # a mesma recusa, com o caminho certo (a ação que vale para a linha)
    "nao_se_aplica_excluir": TEXTO_SAIDA_SO_DEPENDENTE,
    "so_recepcao": "Isto é da recepção (ou do gestor da unidade).",
    "so_gestor": "Isto é do gestor da unidade (ou do administrador do sistema).",
    "so_admin": "Isto é só do administrador do sistema.",
    "so_sistema": "Isto só o sistema faz (rotina ou carga), não uma pessoa.",
    "familia_ocupada": ("Outra pessoa está mexendo nesta família agora. Espere alguns segundos e "
                        "tente de novo."),
    "contrato_mudou": TEXTO_MUDOU_CONTRATO,
    "chave_faltando": "Abra o \"o que vai acontecer\" de novo e confirme.",
    # Q-C (dono, 15/12): a isenção da multa própria do dependente pede o motivo
    "isencao_sem_motivo": "Para isentar a multa, escreva o motivo (fica registrado no histórico).",
    # BUG-1 (C2): a chave que não é da prévia deste ato (forjada, de outro ato ou de um termo)
    "chave_invalida": "Esta confirmação não é deste pedido. Abra o \"o que vai acontecer\" de "
                      "novo e confirme.",
    "confirmacao_faltando": "Marque: %(pergunta)s",
    "sem_modulo_termos": ("Isto se faz com o termo assinado, e o módulo dos termos não está "
                          "instalado. Fale com o administrador."),
    # E3: a inclusão nasce do PEDIDO de inclusão (que gera o termo e vai à aprovação da recepção)
    "incluir_pelo_pedido": ("A inclusão de dependente se faz pelo pedido de inclusão (\"Editar "
                            "contrato\" na Gestão de Contratos, ou o link do site): ele gera o termo "
                            "para o titular assinar e vai à aprovação da recepção."),
    "saida_barrada": TEXTO_EXCLUSAO_GESTOR,
    "limite_dependentes": ("O plano %(plano)s permite até %(max)s dependente(s) por família: com "
                           "esta mudança ficariam %(n)s."),
    "sem_nascimento": TEXTO_SEM_NASCIMENTO,
    "menor_de_18": TEXTO_MENOR_DE_18,
    "falecimento_nao_confirmado": ("O falecimento de %(p)s ainda não foi confirmado pelo gestor "
                                   "(\"Confirmar falecimento\" no cadastro)."),
    # Q-B (dono, 15/12): vale também para receber alguém de outra família (mudar de titular), e
    # diz de quem é a multa
    "cobranca_em_aberto": ("%(p)s tem cobrança da família em aberto (%(v)s): a multa de saída de "
                           "%(quem)s. Quite ou fale com o gestor antes de incluir, voltar ou "
                           "receber alguém de outra família."),
    # E5 (obra ARQ F3, etapa 3): o termo de saída desta família ainda sem assinatura (era a frase da
    # janela do balcão, `porta_unica._gz_janela_*`, e a do FR14, `saida._gz_salvar`) — um texto só
    "termo_aberto": ("Já existe o termo %(n)s desta família esperando a assinatura. Conclua ou "
                     "descarte antes."),
    # BUG-7 (C3; decisão do dono de 15/12): a multa de quem sai não teria como ser cobrada — antes,
    # ela sumia em silêncio (`_gz_faturar` sem produto não lança nada)
    "multa_sem_produto": ("A saída de %(p)s tem multa de %(v)s, mas o plano não tem o produto da "
                          "taxa: fale com o gestor."),
    # a regra recusou com o texto da dona que ainda não tem código próprio (E1: as prévias de hoje)
    "regra": "%(texto)s",
}


def recusa(codigo, **valores):
    """{"codigo", "texto"} da recusa `codigo`, com os `valores` no texto."""
    modelo = RECUSAS.get(codigo) or RECUSAS["regra"]
    texto = modelo % valores if valores else modelo
    return {"codigo": codigo, "texto": texto}


def recusa_da_regra(texto):
    """A recusa de uma regra que ainda devolve só o texto (as prévias de hoje, E1)."""
    return {"codigo": "regra", "texto": " ".join(str(texto or "").split("\n\n")).strip()
            or "Não é possível."}


# ── números ───────────────────────────────────────────────────────────────────────────────────
def reais(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def data(dia):
    return dia.strftime("%d/%m/%Y") if dia else ""


# ── frases do motor (as que já nascem aqui) ───────────────────────────────────────────────────
#: os porquês fixos da saída sem multa (§1.5 item 3)
PORQUES_SEM_MULTA = {
    "desistencia": "dentro dos 7 dias da desistência (até %(ate)s)",
    "cumprida": "permanência mínima cumprida",
    "sem_multa_no_plano": "o plano não tem multa",
    "falecimento": "falecimento",
    "isencao": "isenção do gestor",
    "reajuste": "discordância do reajuste",
    "proprio": "a saída é a pedido da própria pessoa",
    "troca": "troca no mesmo termo: quem entra fica com o tempo que faltava",
    "sem_clausula": "entrou antes da cláusula de multa do dependente",
    "mudar_titular": "mudança de titular (as datas seguem com a pessoa)",
    # BUG-3 (C2): as exceções da regra única `_gz_multa_propria_na_saida`
    "nao_escolheu": "a saída não foi escolha da família (a pedido próprio ou mudança de família)",
    "cascata": "a multa está na conta do cancelamento da família",
}


def frase_multa(multa):
    """A frase da multa da prévia (`multa` no contrato da prévia), ou ""."""
    if not multa:
        return ""
    if multa.get("valor"):
        meses = multa.get("meses") or 0
        texto = ("Multa por saída antecipada: %(v)s (%(n)s mês(es) restante(s)), cobrada à "
                  "parte.") % {"v": reais(multa["valor"]), "n": meses}
        pessoas = multa.get("pessoas") or []
        if len(pessoas) > 1:
            texto += " " + ("Por pessoa: %s.") % "; ".join(
                "%s %s" % (p["nome"], reais(p["valor"])) for p in pessoas if p.get("valor"))
        if multa.get("a_conferir"):
            texto += " " + ("A multa será conferida pelo gestor.")
        return texto
    if multa.get("porque"):
        return ("Sem multa: %s.") % multa["porque"]
    return ""


def frase_isencao(motivo, quem=""):
    """Q-C (C2): o registro da isenção da multa própria no histórico da saída."""
    texto = " ".join(str(motivo or "").split())[:300]
    return ("Multa própria isenta pelo gestor%s: %s." % (" (%s)" % quem if quem else "", texto))


def frase_consultas(consultas, nome):
    """S3: as consultas marcadas de quem sai — ficam "sem convênio" (particular) para a recepção."""
    if not consultas or not consultas.get("quantas"):
        return ""
    return ("%(n)s consulta(s) marcada(s) de %(nome)s (a próxima em %(dia)s): ficam sem o "
             "convênio, como particular — a recepção confirma com a pessoa.") % {
        "n": consultas["quantas"], "nome": nome, "dia": data(consultas.get("proxima"))}


def frase_troca_sem_vaga(usadas, maximo, meses, taxa):
    """S1: a troca acima do limite NÃO é recusada — entra como inclusão a mais, com a taxa."""
    texto = ("A família já usou %(u)s de %(m)s troca(s) nos últimos %(p)s meses: quem entra conta "
              "como inclusão a mais") % {"u": usadas, "m": maximo, "p": meses}
    if taxa:
        return texto + " " + ("e paga a taxa de inclusão de dependente (%s).") % reais(taxa)
    return texto + "."


def frases_saida_por_si(acao, pessoa, titular, mensalidade):
    """E5 (obra ARQ F3, etapa 3): o "o que vai acontecer" da saída assinada pelo PRÓPRIO dependente
    — `sair_proprio` (Q49) e `virar_titular` (Q56). Eram as frases da janela do balcão
    (`porta_unica._gz_janela_sair_proprio`/`_gz_janela_virar_titular`), com a palavra antiga
    "vaga de substituição"; agora todo canal imprime estas. `pessoa`/`titular`: os nomes;
    `mensalidade`: o campo da prévia ({antes, depois})."""
    valores = {"p": pessoa, "t": titular, "a": reais(mensalidade.get("antes")),
               "d": reais(mensalidade.get("depois"))}
    conta = "a mensalidade de %(t)s vai de %(a)s para %(d)s" % valores
    avisado = "%(t)s é avisado da saída (não precisa concordar)" % valores
    if acao == "virar_titular":
        return [
            "%(p)s sai da família de %(t)s e abre o próprio contrato, com a conta de luz no nome "
            "dele" % valores,
            "a saída não gasta troca da família de %(t)s" % valores,
            "o contrato novo feito até 30 dias depois da saída continua o prazo para uso do "
            "desconto (não recomeça)",
            conta,
            "quem assina o termo de saída é %(p)s, aqui, no papel (com documento com foto); "
            "assinado, abra o Contrato novo" % valores,
            avisado,
        ]
    return [
        "%(p)s sai da família de %(t)s; o contrato de %(t)s continua" % valores,
        "quem assina o termo de saída é %(p)s, aqui, no papel (com documento com foto)" % valores,
        "sem multa e sem gastar troca da família",
        avisado,
        conta,
    ]


ETAPAS = {
    "pedido": "Pedido registrado",
    "termo": "Termo gerado",
    "efeito": "Feito",
}


def texto_resultado(resultado):
    """"Pronto. <o que ficou feito>. <quando vale>. <o que falta>." — ou a recusa."""
    if not resultado.get("ok"):
        return (resultado.get("recusa") or {}).get("texto") or ("Não foi feito.")
    partes = [("Pronto."), ETAPAS.get(resultado.get("etapa"), "Feito") + "."]
    efetivo = resultado.get("efetivo_em") or ""
    if efetivo and efetivo != "agora":
        partes.append(("Vale %s.") % efetivo)
    if resultado.get("proximo_passo"):
        partes.append(resultado["proximo_passo"])
    return " ".join(partes)
