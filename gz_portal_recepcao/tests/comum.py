# -*- coding: utf-8 -*-
"""O cenário dos testes da Gestão de Contratos (R1): as CINCO unidades (regra 6 do projeto), cada uma
com o seu convênio e um pedido em cada situação das abas, e as recepcionistas.

Os pedidos e os termos nascem pelo mesmo caminho dos testes da conferência do autoatendimento
(`gz_clinica_adesao/tests/test_conferencia.py`, `_Cenario`): a primitiva da inclusão (dependentes
aguardando aprovação) e o termo como o `gz_sign` deixa (assinado, com o PDF final).

Obra 0811 (T0, parecer ODO-6): o formulário da página se lê pela ÁRVORE (`lxml.html` + XPath; não há
`cssselect` no venv), não por regex — a ordem dos atributos (o QWeb escreve os fixos antes dos
`t-att-*`), um `class=` a mais, aspas e entidades não mudam o que o teste lê. `CSRF`, `ATO` e
`VERSAO` continuam com a interface de antes (`CSRF.search(html).group(1)`), agora pela árvore.
"""
import base64
import io
import re
from datetime import timedelta

from lxml import html as lxml_html
from PIL import Image

from odoo import fields
from odoo.tests import new_test_user

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

GRUPO = "gz_portal_recepcao.group_recepcao_contratos"
AREA = "/recepcao/contratos"
SIGLAS = ("ALF", "BRV", "CRZ", "DLT", "ECO")
#: a recepcionista usa navegador (sem ele, o registro de RPC do gz_mcp tenta gravar e reclama)
NAVEGADOR = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/141.0 Safari/537.36")

# ── o formulário pela árvore (T0) ─────────────────────────────────────────
#: onde os ajudantes procuram: o conteúdo da página (`main#gz-conteudo`) — a casca tem formulários
#: com token ANTES dele (unidade, tema, Sair). Sem ele, o `main`; sem `main`, a página inteira.
CONTEUDO = '//*[@id="gz-conteudo"]'
#: o formulário do conteúdo que leva o token
FORM_PADRAO = '//form[.//input[@name="csrf_token"]]'
#: a revisão do Corrigir e do Editar: o formulário que CONFIRMA — o botão `etapa=confirmar` ou, no
#: Editar com papel obrigatório (sem esse botão), o "imprimir para assinar"
#: (`formaction=…?etapa=confirmar`)
FORM_CONFIRMAR = ('//form[.//button[@name="etapa"][@value="confirmar"]'
                  ' or .//*[contains(@formaction, "etapa=confirmar")]]')
#: a confirmação do pedido de cancelamento que leva à retenção ("Registrar e ligar para o titular")
FORM_CANCELAMENTO_LIGAR = ('//form[contains(@action, "/cancelamento/ligar")'
                           ' or .//*[contains(@formaction, "/cancelamento/ligar")]]')


def arvore(html):
    """A página (o texto do HTML) como árvore do `lxml.html`; árvore ou elemento passam direto."""
    if not isinstance(html, (str, bytes)):
        return html
    if not html.strip():
        html = "<html><body></body></html>"
    return lxml_html.document_fromstring(html)


def conteudo(html):
    """O `main#gz-conteudo` da página (sem ele, o `main`; sem `main`, a página inteira)."""
    pagina = arvore(html)
    achados = pagina.xpath(CONTEUDO) or pagina.xpath("//main")
    return achados[0] if achados else pagina


def valor(html, nome, vazio=False):
    """O valor do 1º `<input name=nome>` do conteúdo, na ordem do documento. Só o `csrf_token`, se
    o conteúdo não tiver, vem da página (o token é o mesmo em toda ela e pode estar só na casca); o
    `ato` e a `versao` da casca não servem de reserva — esconderiam um formulário sem código. None
    se não houver. Sem `vazio`, pula o campo de valor vazio — como o regex de antes."""
    pagina = arvore(html)
    for escopo in (conteudo(pagina),) + ((pagina,) if nome == "csrf_token" else ()):
        for campo in escopo.iter("input"):
            texto = campo.get("value")
            if campo.get("name") == nome and texto is not None and (vazio or texto):
                return texto
    return None


def formulario(html, form_xpath=FORM_PADRAO):
    """O formulário que `form_xpath` acha DENTRO do conteúdo (`conteudo`; o `//` do começo vale a
    partir dele): None se nenhum; mais de um é erro (o XPath é ambíguo)."""
    caminho = "." + form_xpath if form_xpath.startswith("//") else form_xpath
    achados = conteudo(html).xpath(caminho)
    if len(achados) > 1:
        raise AssertionError("%d formulários para %s: use um XPath mais específico"
                             % (len(achados), form_xpath))
    return achados[0] if achados else None


def _opcoes_escolhidas(select):
    """Os valores que o navegador manda de um `<select>`: a opção marcada (sem `multiple`, a última
    marcada; sem nenhuma, a 1ª habilitada) ou as marcadas (`multiple`)."""
    opcoes = list(select.iter("option"))
    marcadas = [o for o in opcoes if o.get("selected") is not None]
    if select.get("multiple") is None:
        marcadas = marcadas[-1:] or [o for o in opcoes if o.get("disabled") is None][:1]
    return [o.get("value") if o.get("value") is not None else " ".join(o.text_content().split())
            for o in marcadas if o.get("disabled") is None]


def campos(html, form_xpath=FORM_PADRAO):
    """O que o navegador mandaria do formulário (o elemento, ou o que `form_xpath` acha na página)
    sem ninguém digitar nada: os ocultos, os rádios e checkboxes MARCADOS (o atributo `checked`
    presente: o Odoo 19 escreve `checked="True"`), os selects e o texto que já vem no `textarea` (o
    servidor devolve nele o que foi digitado, na volta de um erro). Fica de fora o campo sem nome,
    desabilitado (ou num `fieldset` desabilitado), o `input` de digitar (o teste preenche), botão e
    arquivo. Nome repetido vira lista, na ordem da página; nome único, o valor."""
    form = html if getattr(html, "tag", None) == "form" else formulario(html, form_xpath)
    if form is None:
        raise AssertionError("nenhum formulário para %s" % form_xpath)
    lido = {}
    for campo in form.iter("input", "select", "textarea"):
        nome = campo.get("name")
        if not nome or campo.get("disabled") is not None or campo.xpath(
                "ancestor::fieldset[@disabled]"):
            continue
        if campo.tag == "select":
            valores = _opcoes_escolhidas(campo)
        elif campo.tag == "textarea":
            # como o navegador: a 1ª quebra de linha logo depois de <textarea> não conta
            texto = campo.text or ""
            valores = [texto[1:] if texto.startswith("\n") else texto]
        else:
            tipo = (campo.get("type") or "text").lower()
            if tipo == "hidden":
                valores = [campo.get("value", "")]
            elif tipo in ("radio", "checkbox") and campo.get("checked") is not None:
                valores = [campo.get("value", "on")]
            else:
                continue
        lido.setdefault(nome, []).extend(valores)
    return {nome: (lista if len(lista) > 1 else lista[0]) for nome, lista in lido.items() if lista}


class _Achado:
    """O resultado de `_Campo.search`, como o `re.Match` de antes: `.group(1)` é o valor."""

    def __init__(self, texto):
        self.texto = texto

    def group(self, indice=1):
        if indice != 1:
            raise IndexError("só há o grupo 1 (o valor do campo)")
        return self.texto


class _Campo:
    """`CSRF`, `ATO`, `VERSAO`: a interface do regex de antes (`.search(html)` → achado ou None),
    lida pela árvore (`valor`)."""

    def __init__(self, nome, vazio=False):
        self.nome = nome
        self.vazio = vazio

    def search(self, html):
        texto = valor(html, self.nome, self.vazio)
        return None if texto is None else _Achado(texto)


CSRF = _Campo("csrf_token")
ATO = _Campo("ato")
VERSAO = _Campo("versao", vazio=True)


def senha(usuario):
    """A senha que o `new_test_user` dá (o login completado com "x" até 8 letras)."""
    return usuario.login + "x" * (8 - len(usuario.login))


def jpeg(cor=(30, 120, 200), tamanho=(64, 48)):
    saida = io.BytesIO()
    Image.new("RGB", tamanho, cor).save(saida, format="JPEG", quality=90)
    return base64.b64encode(saida.getvalue())


class CenarioRecepcao(_Cenario):

    @classmethod
    def _montar_recepcao(cls):
        env = cls.env
        cls.pdfs = {}
        cls._seq = 0
        cls.hoje = fields.Date.context_today(env["res.partner"])
        cls.unidades = env["res.company"]
        cls.dados = {}
        for n, sigla in enumerate(SIGLAS, 1):
            empresa = env["res.company"].create({
                "name": "Unidade %s (recepção)" % sigla,
                "gz_adesao_nome_unidade": "Convsul %s" % sigla,
                "gz_rc_ligada": True,
            })
            empresa.partner_id.tz = "America/Sao_Paulo"
            cls.unidades |= empresa
            cls.dados[empresa.id] = cls._montar_unidade(empresa, sigla, n)
        cls.u1, cls.u2, cls.u3, cls.u4, cls.u5 = cls.unidades
        cls.recep = {}
        for empresa, sigla in zip(cls.unidades, SIGLAS):
            cls.recep[empresa.id] = new_test_user(
                env, login="rc_%s" % sigla.lower(), name="Rosana Recepção %s" % sigla,
                groups="base.group_portal,%s" % GRUPO,
                company_id=empresa.id, company_ids=[(6, 0, empresa.ids)])
        cls.recep_12 = new_test_user(
            env, login="rc_alf_brv", name="Bia Duas Unidades", groups="base.group_portal,%s" % GRUPO,
            company_id=cls.u1.id, company_ids=[(6, 0, (cls.u1 | cls.u2).ids)])
        cls.portal_sem_grupo = new_test_user(
            env, login="rc_portal_comum", name="Paulo Portal Comum", groups="base.group_portal",
            company_id=cls.u1.id, company_ids=[(6, 0, cls.u1.ids)])
        cls.interno = new_test_user(
            env, login="rc_interno", name="Ivo Interno", groups="base.group_user",
            company_id=cls.u1.id, company_ids=[(6, 0, cls.u1.ids)])
        # FR13: a pergunta de segunda-feira (modal) não abre por cima dos testes antigos — a semana
        # de hoje já respondida em cada unidade (os testes da FR13 usam datas próprias)
        if "gz.recepcao.envio.semana" in env:
            for empresa in cls.unidades:
                ano, semana, _d = empresa._gz_hoje().isocalendar()
                env["gz.recepcao.envio.semana"].sudo().create({
                    "empresa_id": empresa.id, "semana": "%04d-W%02d" % (ano, semana),
                    "resposta": "sim"})

    @classmethod
    def _montar_unidade(cls, empresa, sigla, n):
        """Um convênio da unidade e um pedido em cada situação. Devolve {chave: pedido}."""
        coop, titular, vinculo = cls._convenio(
            empresa, sigla, "+55 48 9990%d-00%02d" % (n, n), _cpf("71%d340001" % n), cls.hoje)
        vinculo.numero_identificacao = "55%d1234-%d" % (n, n)
        titular.name = "Marina %s Lima" % sigla
        pedidos = {"titular": titular, "vinculo": vinculo, "coop": coop}

        def mais_titular(letra):
            outro = cls.env["res.partner"].create({
                "name": "Titular %s %s Souza" % (letra, sigla), "is_paciente": True,
                "data_nascimento": NASCIMENTO_ADULTO,
                "vat": _cpf("7%d%d%06d" % (n, "ABCDEFGHIJ".index(letra), cls._proximo())),
                "phone": "+55 48 99%d%02d-1%03d" % (n, cls._seq % 99, cls._seq)})
            outro_vinculo = cls.env["gz.clinica.paciente.convenio"].create({
                "paciente_id": outro.id, "convenio_id": coop.id,
                "numero_identificacao": "UC-%s-%s" % (sigla, letra),
                "data_adesao": cls.hoje - timedelta(days=90)})
            return outro, outro_vinculo

        # Para conferir: inclusão com o termo assinado; cadastro novo com as fotos.
        t, v = mais_titular("A")
        conf = cls._pedido(t, v, empresa, nomes=["Lia %s Dias" % sigla], termo="assinado")
        pedidos["conferir"] = conf
        t, v = mais_titular("B")
        cad = cls._pedido(t, v, empresa, nomes=["Davi %s Dias" % sigla], termo="assinado")
        cad.write({"tipo": "cadastro", "tipo_documento": "cnh", "t_nome": "Carla %s Pereira" % sigla,
                   "t_uc": "88%d7766-%d" % (n, n), "t_nascimento": "1988-03-14",
                   "t_endereco": "Rua das Hortênsias", "t_numero": "120", "t_bairro": "Centro",
                   "t_cidade": "Forquilhinha", "t_uf": "SC",
                   "cpf": re.sub(r"\D", "", _cpf("52998%d247" % n)),
                   "foto_conta": jpeg((200, 200, 200)), "foto_documento": jpeg((10, 200, 10)),
                   "alertas": "CPF da dependente já está em outra família"})
        pedidos["conferir_cadastro"] = cad
        # Esperando: documentos (cadastro sem as fotos), vai trazer na recepção, reassinatura.
        t, v = mais_titular("C")
        docs = cls._pedido(t, v, empresa, nomes=["Edu %s Dias" % sigla], termo="assinado")
        docs.write({"tipo": "cadastro", "tipo_documento": "cnh", "t_nome": "Joao %s Neto" % sigla})
        pedidos["documentos"] = docs
        t, v = mais_titular("D")
        rec = cls._pedido(t, v, empresa, nomes=["Gil %s Dias" % sigla], termo="assinado")
        rec.write({"tipo": "cadastro", "tipo_documento": "cnh", "t_nome": "Patricia %s Lemos" % sigla,
                   "docs_escolha": "recepcao"})
        pedidos["recepcao"] = rec
        t, v = mais_titular("E")
        reass = cls._pedido(t, v, empresa, nomes=["Ivo %s Dias" % sigla], termo="assinado")
        reass.write({"termo_alerta": "recusado"})
        pedidos["reassinatura"] = reass
        # Nunca assinou (é do CRM, não aparece em aba nenhuma).
        t, v = mais_titular("F")
        pedidos["crm"] = cls._pedido(t, v, empresa, nomes=["Juca %s Dias" % sigla],
                                     termo="em_assinatura", estado="aguardando_assinatura")
        # Ligar: a mensagem não chegou.
        t, v = mais_titular("G")
        ligar = cls._pedido(t, v, empresa, nomes=["Kai %s Dias" % sigla], termo="assinado")
        ligar.write({"aviso_falhou": True, "termo_alerta": "vencido"})
        cls.env["gz.clinica.adesao.envio"].sudo().create({
            "adesao_id": ligar.id, "company_id": empresa.id, "momento": "termo_copia",
            "chave": "termo_copia:teste:%s" % ligar.id, "destinatario": "solicitante",
            "estado": "falhou"})
        pedidos["ligar"] = ligar
        # Resolvidos: aprovado agora; aprovado há 40 dias (fora); encerrado sem nunca ter sido
        # enviado (fora).
        t, v = mais_titular("H")
        ok = cls._pedido(t, v, empresa, nomes=["Lu %s Dias" % sigla], termo="assinado")
        ok.write({"estado": "concluida", "concluida_em": fields.Datetime.now(),
                  "primeiro_envio_em": fields.Datetime.now()})
        pedidos["resolvido"] = ok
        t, v = mais_titular("I")
        velho = cls._pedido(t, v, empresa, nomes=["Mel %s Dias" % sigla], termo="assinado")
        velho.write({"estado": "concluida",
                     "concluida_em": fields.Datetime.now() - timedelta(days=40)})
        pedidos["resolvido_velho"] = velho
        t, v = mais_titular("J")
        nunca = cls._pedido(t, v, empresa, nomes=["Noa %s Dias" % sigla])
        nunca.write({"estado": "cancelada"})
        pedidos["cancelado_sem_envio"] = nunca
        return pedidos

    @classmethod
    def _proximo(cls):
        cls._seq += 1
        return cls._seq

    # ── HTTP ──────────────────────────────────────────────────────────
    def authenticate(self, user, password, **kw):
        sessao = super().authenticate(user, password, **kw)
        self.opener.headers["User-Agent"] = NAVEGADOR
        return sessao

    def _entrar(self, usuario):
        """Sessão da recepcionista."""
        self.authenticate(usuario.login, senha(usuario))

    def _csrf(self, html):
        token = valor(html, "csrf_token")
        self.assertTrue(token, "a página não trouxe o token do formulário")
        return token

    def _get(self, caminho, **kw):
        return self.url_open(caminho, allow_redirects=kw.pop("allow_redirects", False), **kw)

    def _post(self, caminho, dados, pagina=AREA, **kw):
        token = self._csrf(self.url_open(pagina).text)
        return self.url_open(caminho, data=dict(dados, csrf_token=token),
                             allow_redirects=kw.pop("allow_redirects", False), **kw)

    def _escolher(self, empresa):
        return self._post(AREA + "/unidade", {"unidade": str(empresa.id)}, pagina=AREA + "/unidade")

    # ── R2: formulários que gravam ─────────────────────────────────────
    def _form(self, pagina):
        """(csrf, código de ato, versão) da página `pagina` (os primeiros, na ordem da página)."""
        html = arvore(self.url_open(pagina).text)
        return (self._csrf(html), valor(html, "ato") or "",
                valor(html, "versao", vazio=True) or "")

    def _ato(self, caminho, dados, pagina, **kw):
        """POST de um ato com o token e um código de ato da `pagina`."""
        csrf, ato, versao = self._form(pagina)
        valores = dict({"csrf_token": csrf, "ato": ato}, **dados)
        if versao and "versao" not in dados:
            valores["versao"] = versao
        return self.url_open(caminho, data=valores, allow_redirects=kw.pop("allow_redirects", False),
                             **kw)

    @staticmethod
    def _erros(html):
        """Os textos de erro da página (a mensagem de um teste que falhou; `test_r2_acoes` também
        confere o que a recusa mostra): os blocos `gz-erro`/`gz-erros` com texto ou, na página
        neutra (404, 429), o título e o parágrafo que vem logo depois."""
        pagina = arvore(html)
        textos = [" ".join(bloco.text_content().split()) for bloco in pagina.xpath(
            '//*[contains(concat(" ", normalize-space(@class), " "), " gz-erro ")'
            ' or contains(concat(" ", normalize-space(@class), " "), " gz-erros ")]')]
        textos = [texto for texto in textos if texto]
        if textos:
            return textos
        return [" ".join(" ".join(e.text_content().split()) for e in (titulo, depois))
                for titulo in pagina.iter("h1")
                for depois in [titulo.getnext()] if depois is not None and depois.tag == "p"]

    @staticmethod
    def _checklist_ok(pedido):
        """As respostas do checklist todo "Confere" (e a UC certa) do pedido."""
        if pedido.tipo == "cadastro":
            dados = {"c%d" % n: "sim" for n in (1, 2, 3, 5, 6)}
            dados["uc4"] = re.sub(r"\D", "", pedido.t_uc)[-4:]
            return dados
        return {"c1": "sim", "c2": "sim"}


def codigo_da_folha(alvo):
    """O4B (C6): o código da folha de assinatura de `alvo` — um termo de saída (gz.contrato) ou um
    pedido em papel (gz.clinica.adesao) — como a impressão do balcão o grava (a folha é gerada)."""
    alvo = alvo.sudo()
    if alvo._name == "gz.clinica.adesao":
        termos = alvo._gz_termos_a_assinar()
        for termo in termos:
            alvo.env["gz.recepcao.contrato"]._gz_folha_assinatura(alvo, termo)
        return termos[:1].gz_rc_papel_codigo or ""
    alvo.env["gz.recepcao.saida"]._gz_folha(alvo.company_id, alvo)
    return alvo.gz_rc_papel_codigo or ""

