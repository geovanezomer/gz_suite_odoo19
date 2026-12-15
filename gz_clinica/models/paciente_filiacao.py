# -*- coding: utf-8 -*-
"""Filiação do paciente: nome da mãe e nome do pai (19/10/2026, entrega 1910b).

Pedido do dono: o dependente NOVO entra na família com o nome da mãe e o nome do pai, e os dois
saem impressos no Anexo I do termo (`gz_contratos_clinica`). Os dois são obrigatórios para quem
entra a partir de agora — no autoatendimento (`gz_clinica_adesao`, que usa a regra de texto
daqui) e no balcão. Quem já é dependente não é bloqueado: a recepção completa na ficha quando puder.

**A trava mora no VÍNCULO** (FF2, 19/10/2026; F1-B1 da auditoria funcional): até a f1 ela lia o
comando da aba Convênio da ficha (linha nova e ativa), e duas portas ficavam abertas — a linha criada
DESLIGADA e religada depois, e o vínculo gravado direto no modelo (RPC, importação). Agora quem
confere é `gz.clinica.paciente.convenio` (`_gz_conferir_filiacao_vals` / `_gz_conferir_filiacao_write`,
em `inclusao_dependentes.py`), no `create` e no `write`, antes do INSERT: a pessoa que passa a ser
dependente ATIVA no vínculo pela primeira vez (FF3: também o vínculo ativo que vira dependente e o
que troca de pessoa). A mensagem é uma só: `_gz_exigir_filiacao`, aqui.

**Obrigatório só onde a unidade quer** (FL1, 20/10/2026, pacote 2010c — pedido do dono: "deixe os
campos nome do pai e mãe opcional no cadastro, e registre isso nas configurações"): a chave por
empresa `res.company.gz_filiacao_obrigatoria` ("Nome dos pais obrigatório", Definições), padrão
DESLIGADA. Ligada = o comportamento da 1910b (a trava no vínculo, o site exige, o servidor exige).
Desligada = os dois campos continuam na ficha, no balcão, no site e na conferência e podem ficar em
branco; preenchidos, valem as MESMAS regras de texto (`filiacao_limpa`/`filiacao_problema`, sempre);
no Anexo I, vazio sai "Não informado". Quem decide é a empresa do VÍNCULO — a "Filial que atende" do
convênio, a mesma regra dos termos (`_gz_empresa_da_filiacao`, em `inclusao_dependentes.py`) — e, no
autoatendimento, a empresa do pedido.

Valem para qualquer paciente (o titular também pode ter), mas só são PEDIDOS para dependente.
Dado pessoal de terceiros (LGPD): ficam no cadastro, na conferência e no contrato — sem
rastreamento no histórico (`tracking`), e fora do alcance do portal e do usuário público
(`groups`): quem lê pelo site é o código, em `sudo`, depois do token.
"""
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

#: tamanho máximo de cada nome (o mesmo no snippet do autoatendimento)
FILIACAO_MAX = 120
#: os dois campos do paciente
CAMPOS_FILIACAO = ("gz_nome_mae", "gz_nome_pai")
#: Invisíveis que o Unicode NÃO marca como formatação (G1-B2 da auditoria de segurança da 1910b,
#: FF2): os "preenchedores" do hangul são LETRA (categoria Lo — o `isalpha` os contava, e "ㅤㅤㅤ"
#: passava por nome de três letras), o branco do braille e a nota nula são símbolo (So), os do
#: khmer e o CGJ são marca (Mn). Os de formatação (Cf: bidi como U+202E, largura zero, BOM, hífen
#: suave, separador mongol…) saem pela categoria; os seletores de variação, pela faixa.
PREENCHEDORES = frozenset(
    "\u115f\u1160\u3164\uffa0"      # HANGUL CHOSEONG/JUNGSEONG FILLER, HANGUL FILLER, HALFWIDTH
    "\u2800\U0001d159"                # BRAILLE PATTERN BLANK, MUSICAL SYMBOL NULL NOTEHEAD
    "\u17b4\u17b5\u034f")            # KHMER VOWEL INHERENT AQ/AA, COMBINING GRAPHEME JOINER


#: Categorias que somem em silêncio: formatação (Cf) e — FF3, F2-I1 da confirmação de segurança da
#: f2 — uso privado (Co: U+E000…U+F8FF e os planos 15 e 16; não é letra de nenhuma língua e ia para
#: o cadastro e para o Anexo I como um quadradinho).
CATEGORIAS_INVISIVEIS = ("Cf", "Co")
#: Categorias recusadas como CONTROLE: Cc (NUL, BEL, ESC…) e — FF3, F2-B4 — o surrogate solto (Cs,
#: U+D800…U+DFFF: chega pelo JSON como "\ud800", passava pela regra e o INSERT caía com
#: `UnicodeEncodeError`, erro 500).
CATEGORIAS_CONTROLE = ("Cc", "Cs")


def _invisivel(letra):
    """Formatação (Cf), uso privado (Co) ou seletor de variação: não aparece como letra."""
    return (unicodedata.category(letra) in CATEGORIAS_INVISIVEIS
            or "\ufe00" <= letra <= "\ufe0f" or "\U000e0100" <= letra <= "\U000e01ef")


def filiacao_limpa(texto):
    """A regra dos nomes: só TEXTO — o que não é `str` vira ``""`` e nunca `str()` de objeto (um
    dicionário ou uma lista vindos da rota pública iam para o Anexo I como "{'a': …}", G1-B2) —,
    sem os invisíveis (`_invisivel` some; o preenchedor, que aparece como branco, vira espaço), na
    forma composta do Unicode (NFC — FF3: "e" + acento combinante vira "é", como se digita), com
    os espaços aparados e juntados (todo espaço Unicode, tab e quebra contam como espaço). O
    caractere de CONTROLE que não é espaço (NUL, BEL, ESC…) e o surrogate solto FICAM, para
    `filiacao_problema` recusar com a frase de sempre — antes, o NUL chegava ao banco (erro 500).
    Vazio → ``""``. O autoatendimento usa a mesma limpeza no nome do dependente."""
    if not isinstance(texto, str):
        return ""
    visivel = "".join(" " if letra.isspace() or letra in PREENCHEDORES
                      else "" if _invisivel(letra) else letra for letra in texto)
    return " ".join(unicodedata.normalize("NFC", visivel).split())


def tem_controle(texto):
    """Há caractere de controle (Cc: NUL, BEL, ESC…) ou surrogate solto (Cs) no texto JÁ LIMPO?
    (os espaços já saíram)"""
    return any(unicodedata.category(letra) in CATEGORIAS_CONTROLE for letra in texto or "")


def filiacao_tipo_problema(env, valor, rotulo):
    """O valor que chega de fora (rota pública, RPC) não é texto? → "Confira o …" (``None`` se é
    texto ou vazio: `None`/`False`/``""`` são "não informado", decisão de quem chama)."""
    if valor in (None, False, "") or isinstance(valor, str):
        return None
    return env._("Confira o %s.", rotulo)


def filiacao_problema(env, texto, rotulo):
    """O que está errado no nome JÁ LIMPO (``None`` se nada): sem controle, sem números, com
    letras, até `FILIACAO_MAX` caracteres. Vazio não é problema aqui — obrigatório é decisão de
    quem chama. `rotulo`: "nome da mãe", "nome do pai" (ou "nome da mãe de Ana", no
    autoatendimento)."""
    if not texto:
        return None
    if tem_controle(texto):
        return env._("Confira o %s.", rotulo)
    if any(c.isdigit() for c in texto):
        return env._("O %s não pode ter números.", rotulo)
    if len(texto) > FILIACAO_MAX:
        return env._("O %(r)s passa de %(m)s letras: abrevie os sobrenomes do meio.",
                     r=rotulo, m=FILIACAO_MAX)
    if sum(1 for c in texto if c.isalpha()) < 3:
        return env._("Confira o %s.", rotulo)
    return None


class ResCompanyFiliacao(models.Model):
    """A chave da unidade (FL1, 20/10/2026): o dependente novo precisa dos dois nomes?"""
    _inherit = "res.company"

    gz_filiacao_obrigatoria = fields.Boolean(
        "Nome dos pais obrigatório", default=False,
        help="Ligado: a recepção (e o autoatendimento) só inclui dependente novo com o nome da "
             "mãe e o nome do pai. Desligado: os dois campos aparecem e podem ficar em branco "
             "(no Anexo I do termo sai \"Não informado\"). Preenchidos, valem as mesmas regras "
             "de texto nos dois casos. Vale para os convênios atendidos por esta unidade "
             "(\"Filial que atende\").")


class ResConfigSettingsFiliacao(models.TransientModel):
    _inherit = "res.config.settings"

    gz_filiacao_obrigatoria = fields.Boolean(
        related="company_id.gz_filiacao_obrigatoria", readonly=False)


class ResPartnerFiliacao(models.Model):
    _inherit = "res.partner"

    # SEM tracking: o valor iria para o histórico do contato (LGPD, decisão 8 da f1).
    gz_nome_mae = fields.Char(
        "Nome da mãe", groups="base.group_user",
        help="Filiação. Impresso no Anexo I do termo (em branco: \"Não informado\"). "
             "Obrigatório para incluir um dependente novo na família só na unidade que liga "
             "\"Nome dos pais obrigatório\" nas Definições (balcão e autoatendimento); nas "
             "outras, pode ficar em branco. Sem números, ao menos 3 letras, até 120. Dado "
             "pessoal de terceiros: fica no cadastro, na conferência e no contrato.")
    gz_nome_pai = fields.Char(
        "Nome do pai", groups="base.group_user",
        help="Filiação. Impresso no Anexo I do termo (em branco: \"Não informado\"). "
             "Obrigatório para incluir um dependente novo na família só na unidade que liga "
             "\"Nome dos pais obrigatório\" nas Definições (balcão e autoatendimento); nas "
             "outras, pode ficar em branco. Sem números, ao menos 3 letras, até 120. Dado "
             "pessoal de terceiros: fica no cadastro, na conferência e no contrato.")

    @api.constrains("gz_nome_mae", "gz_nome_pai")
    def _check_gz_filiacao(self):
        rotulos = {"gz_nome_mae": self.env._("nome da mãe"), "gz_nome_pai": self.env._("nome do pai")}
        for rec in self:
            for campo in CAMPOS_FILIACAO:
                problema = filiacao_problema(self.env, rec[campo], rotulos[campo])
                if problema:
                    raise ValidationError(problema)

    def _gz_filiacao_normalizar(self, vals):
        """Antes de gravar (G1-B2): a regra inteira AQUI — o NUL não chega ao banco (era erro 500)
        e um objeto nunca vira texto pelo `str()` do campo `Char`; grava-se o texto limpo. A
        restrição `_check_gz_filiacao` continua como garantia."""
        rotulos = {"gz_nome_mae": self.env._("nome da mãe"), "gz_nome_pai": self.env._("nome do pai")}
        for campo in CAMPOS_FILIACAO:
            if campo in vals:
                limpo = filiacao_limpa(vals[campo])
                problema = (filiacao_tipo_problema(self.env, vals[campo], rotulos[campo])
                            or filiacao_problema(self.env, limpo, rotulos[campo]))
                if problema:
                    raise ValidationError(problema)
                vals[campo] = limpo or False

    def _gz_exigir_filiacao(self):
        """O dependente NOVO entra na família com os dois nomes — A regra (uma função só), para a
        unidade que liga "Nome dos pais obrigatório" (quem confere a chave é quem chama: o vínculo,
        pela empresa do convênio — FL1).

        Quem chama é o vínculo (`gz.clinica.paciente.convenio`, `inclusao_dependentes.py`), ANTES
        de gravar: a inclusão dispara as regras do plano e o termo, e nada disso deve começar sem
        eles. Lê o cadastro como está NESTA gravação (a ficha grava os campos do paciente antes das
        linhas do convênio: `write_sequence` do ORM). Só diz o que falta — nunca o valor.

        `_gz_filiacao_onde_informada` (gancho, padrão vazio) acrescenta onde a família já informou
        os dois nomes (o autoatendimento: "Conferir na recepção")."""
        self.ensure_one()
        pessoa = self.sudo()
        faltam = [rotulo for rotulo, valor in ((_("nome da mãe"), pessoa.gz_nome_mae),
                                               (_("nome do pai"), pessoa.gz_nome_pai))
                  if not filiacao_limpa(valor)]
        if not faltam:
            return
        texto = _(
            "Para incluir %(n)s como dependente, preencha \"Nome da mãe\" e \"Nome do pai\" no "
            "cadastro (dados pessoais da ficha, logo abaixo do sexo) — falta: %(f)s. Se a "
            "pessoa não tiver o dado, escreva o que for o caso (por exemplo, \"Não "
            "declarado\").") % {"n": pessoa.name or _("a pessoa"), "f": _(" e ").join(faltam)}
        onde = self._gz_filiacao_onde_informada()
        if onde:
            texto = "%s %s" % (texto, onde)
        raise ValidationError(texto)

    def _gz_filiacao_onde_informada(self):
        """Gancho (padrão vazio): onde os dois nomes desta pessoa JÁ foram informados, para a
        recusa do balcão dizer de onde copiar em vez de a recepção redigitar às cegas (F1-B3 da
        auditoria funcional, FF2). O `gz_clinica` não conhece pedido: o `gz_clinica_adesao`
        responde com o pedido aberto do autoatendimento em que a pessoa está em "Conferir na
        recepção". Devolve a frase (sem os valores) ou ``""``."""
        self.ensure_one()
        return ""

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._gz_filiacao_normalizar(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_filiacao_normalizar(vals)
        return super().write(vals)
