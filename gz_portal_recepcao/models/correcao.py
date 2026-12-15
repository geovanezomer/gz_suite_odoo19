# -*- coding: utf-8 -*-
"""Corrigir, devolver e o "O que mudou" (R3; guia §4 "Corrigir"/"Associado"; parecer 03 §5.3–5.4;
parecer 05 CT/RA/E2–E5) — por herança do pedido do autoatendimento.

**O registro da correção** (`gz.recepcao.correcao`, imutável): quem corrigiu (a recepcionista, o
associado num pedido devolvido, ou o aditivo do "Editar contrato"), como confirmou o dado certo,
os termos antes e depois e o QUE MUDOU — `[{quem, rotulo, antes, depois}]`, gravado pelo SERVIDOR
no momento da correção (o CPF sempre mascarado). É dele que a tela de assinar do associado tira o
"Confira o que mudou" (só depois do código ou do link pessoal, nunca na mensagem do WhatsApp).

**A correção no pedido** (`_gz_salvar_edicao`, gancho H6 do P1): quando é da área (a marca do
servidor `gz_rc_correcao`) ou do associado num pedido DEVOLVIDO, e muda dado que está no termo:

1. os termos ASSINADOS do pedido passam a "valer até o termo corrigido ser assinado"
   (`substituido.py`) — e por isso o termo novo nasce COMPLETO;
2. a correção corre pelo caminho de sempre (`super`, a mesma validação do site);
3. termo que precisava nascer e não nasceu → nada muda (tudo ou nada, CT7);
4. o termo novo é ligado como substituto; o "o que mudou" vem dos dois retratos (antes e depois);
5. a confirmação do celular que valia para assinar (30 min) deixa de valer: o termo corrigido pede
   um código NOVO (RA1/D13).

Mudou só o que não está no termo (o e-mail): nenhum termo novo (CT5).

**Na fila** (`gz.clinica.adesao.envio._gz_por_que_nao_vale`): pedido com "Não fui eu" não manda
NADA ao número do pedido (R2-B2); a mensagem "corrigido pela recepção" de uma correção que já
ganhou outra mais nova não sai (CT6/E5).
"""
from datetime import date, datetime

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_clinica.models.gz_marcas import gz_marca
from odoo.addons.gz_clinica.models.contato import celular_para_tela
from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO
from odoo.addons.gz_clinica_adesao.models.cadastro import CANAL_EQUIPE, CANAL_PAGINA
from odoo.addons.gz_clinica_adesao.models.edicao import (
    CAMPOS_DEPENDENTE, CAMPOS_DO_TERMO, ESTADOS_ABERTOS, LINHAS_DO_PEDIDO)
from odoo.addons.gz_clinica_adesao.models.funil_curto import mascarar_cpf
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro

#: a marca do servidor da correção feita pela área (nunca vem do cliente: `gz_marca`)
MARCA_CORRECAO = "gz_rc_correcao"
#: o "Como você confirmou o dado certo?" do protótipo
COMO_CONFIRMOU = (
    ("documento", "Documento original apresentado no balcão"),
    ("conta", "Conta de luz original apresentada no balcão"),
    ("foto", "Pela foto do documento já enviada"),
)
ORIGENS = [("recepcao", "Corrigido na recepção"),
           ("associado", "Corrigido pelo associado (devolvido)"),
           ("aditivo", "Aditivo (Editar contrato)")]
ROTULOS_TITULAR = {"t_nome": "Nome", "t_nascimento": "Nascimento", "t_sexo": "Sexo",
                   "t_cep": "CEP", "t_endereco": "Rua", "t_numero": "Número",
                   "t_complemento": "Complemento", "t_bairro": "Bairro", "t_cidade": "Cidade",
                   "t_uf": "UF", "t_uc": "UC"}
ROTULOS_DEPENDENTE = {"nome": "Nome", "data_nascimento": "Nascimento", "cpf": "CPF",
                      "sexo": "Sexo", "parentesco": "Relação com o titular", "nome_mae": "Nome da mãe",
                      "nome_pai": "Nome do pai"}
SEXOS = {"M": "Masculino", "F": "Feminino", "O": "Outro"}
#: obra 0811 (O7 do dono): o contato do pedido que a recepção corrige antes da assinatura. Na lista
#: do que mudou, o "antes" do contato fica VAZIO (CD-2: o contato anterior não aparece — podia ser
#: de um estranho, e a lista vai ao associado na tela de assinar).
ROTULOS_CONTATO = {"celular": "Celular", "email": "E-mail"}
MUDANCAS_MAX = 40


def formatar(campo, valor, inteiro=False):
    """O valor de um dado do termo como a pessoa o lê. CPF: mascarado na tela do associado;
    `inteiro=True` (27/10/2026, política única de máscara) no contrato e anexos (o Anexo I do
    aditivo) e nas telas da equipe."""
    if not valor:
        return ""
    if isinstance(valor, datetime):
        valor = valor.date()
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    texto = str(valor)
    if campo in ("cpf", "vat"):
        digitos = "".join(c for c in texto if c.isdigit())
        if inteiro and len(digitos) == 11:
            return "%s.%s.%s-%s" % (digitos[:3], digitos[3:6], digitos[6:9], digitos[9:])
        return mascarar_cpf(texto) or "CPF informado"
    if campo in ("t_cep", "zip"):
        digitos = "".join(c for c in texto if c.isdigit())
        return "%s-%s" % (digitos[:5], digitos[5:]) if len(digitos) == 8 else texto
    if campo in ("t_sexo", "sexo"):
        return SEXOS.get(texto, texto)
    if campo == "parentesco":
        return dict(PARENTESCO).get(texto, texto)
    return " ".join(texto.split())


def diferencas(antes, depois):
    """[{quem, rotulo, antes, depois}] entre dois retratos (`_gz_rc_retrato`)."""
    saida = []
    for chave in list(dict.fromkeys(list(antes) + list(depois))):
        a, d = antes.get(chave), depois.get(chave)
        partes = chave.split(":")
        if partes[0] == "d" and len(partes) == 2:
            if a and not d:
                saida.append({"quem": a[0], "rotulo": "Saiu do pedido", "antes": a[2],
                              "depois": ""})
            elif d and not a:
                saida.append({"quem": d[0], "rotulo": "Incluído", "antes": "", "depois": d[2]})
            continue
        if partes[0] == "d" and not (a and d):
            continue                      # dado de quem entrou ou saiu: a linha acima já diz
        if (a and a[2]) == (d and d[2]) or (not (a and a[2]) and not (d and d[2])):
            continue
        base = d or a
        saida.append({"quem": base[0], "rotulo": base[1], "antes": a[2] if a else "",
                      "depois": d[2] if d else ""})
    return saida[:MUDANCAS_MAX]


class _SemMudanca(Exception):
    """A correção não mudou nada: desfaz a marca dos termos (savepoint)."""


class GzRecepcaoCorrecao(models.Model):
    _name = "gz.recepcao.correcao"
    _description = "Gestão de Contratos: correção de um pedido (o que mudou)"
    _order = "id desc"

    data = fields.Datetime("Quando", required=True, readonly=True,
                           default=fields.Datetime.now)
    # R3-B1 (auditoria de segurança do r3, FR4): `restrict`, não `cascade` — apagar o pedido levava
    # junto a prova da correção. O pedido com correção também recusa o `unlink` (`editar_r4.py`).
    pedido_id = fields.Many2one("gz.clinica.adesao", "Pedido", required=True, readonly=True,
                                index=True, ondelete="restrict")
    empresa_id = fields.Many2one("res.company", "Unidade", readonly=True, index=True)
    usuario_id = fields.Many2one("res.users", "Quem corrigiu", readonly=True,
                                 ondelete="set null")
    usuario_nome = fields.Char("Nome (na hora)", readonly=True)
    origem = fields.Selection(ORIGENS, required=True, readonly=True)
    como = fields.Char("Como confirmou", readonly=True)
    motivo = fields.Char("O que corrigir (devolvido)", readonly=True)
    termo_antigo_ids = fields.Many2many("gz.contrato", "gz_recepcao_correcao_antigo_rel",
                                        "correcao_id", "contrato_id", "Termos antes",
                                        readonly=True)
    termo_novo_ids = fields.Many2many("gz.contrato", "gz_recepcao_correcao_novo_rel",
                                      "correcao_id", "contrato_id", "Termos novos",
                                      readonly=True)
    mudancas = fields.Json("O que mudou", readonly=True,
                           help="[{quem, rotulo, antes, depois}] — o CPF sempre mascarado.")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise UserError(_("O registro da correção é gravado só pelo sistema."))
        return super().create(vals_list)

    def write(self, vals):
        raise UserError(_("O registro da correção não muda: é a prova do que foi corrigido."))

    def unlink(self):
        raise UserError(_("O registro da correção não se apaga."))


class GzClinicaAdesaoCorrecao(models.Model):
    _inherit = "gz.clinica.adesao"

    gz_rc_devolvido_em = fields.Datetime(
        "Devolvido ao associado em", readonly=True, copy=False,
        help="A recepção devolveu o pedido para o associado corrigir pelo link e assinar de novo.")
    gz_rc_devolvido_por_id = fields.Many2one("res.users", "Devolvido por", readonly=True,
                                             copy=False)
    gz_rc_devolvido_motivo = fields.Char("O que corrigir", readonly=True, copy=False)
    gz_rc_aditivo = fields.Boolean(
        "Aditivo ao contrato (Editar contrato)", readonly=True, copy=False,
        help="Pedido do \"Editar contrato\": o termo aditivo de dados do titular ativo (ou a troca "
             "de UC), que vale ao ser assinado. Permanência e multa não mudam.")
    gz_rc_preenchido_por_id = fields.Many2one(
        "res.users", "Contrato preenchido por", readonly=True, copy=False)
    gz_rc_mesma_pessoa = fields.Boolean(
        "Preenchido e aprovado pela mesma pessoa", readonly=True, copy=False,
        help="O Contrato de Dependentes foi preenchido e aprovado pela mesma recepcionista (A9): "
             "vai para o relatório semanal ao gestor.")
    gz_rc_correcao_ids = fields.One2many("gz.recepcao.correcao", "pedido_id", "Correções",
                                         readonly=True)

    # ── o retrato dos dados do termo (o "antes" e o "depois") ───────────
    def _gz_rc_retrato(self, titular=None, linhas=None):
        """{chave: (quem, rótulo, valor)} dos dados que estão no termo: os do titular (cadastro
        novo) e os de cada dependente do pedido. `titular` ({t_campo: valor}) e `linhas`
        ([(id da linha ou None, {campo: valor})], a lista COMPLETA) dão o retrato PROPOSTO, sem
        gravar nada; sem eles, o pedido como está."""
        self.ensure_one()
        registro = self.sudo()
        retrato = {}
        # a prévia da equipe pede os dados inteiros; o que fica gravado para o associado, não
        inteiro = bool(self.env.context.get("gz_dados_inteiros"))
        if registro.tipo == "cadastro":
            for campo in CAMPOS_DO_TERMO:
                valor = titular[campo] if titular and campo in titular else registro[campo]
                retrato["t:%s" % campo] = ("Titular", ROTULOS_TITULAR.get(campo, campo),
                                           formatar(campo, valor, inteiro))
        if linhas is None:
            linhas = [(linha.id, {c: linha[c] for c in CAMPOS_DEPENDENTE})
                      for linha in registro.dependente_ids.filtered(
                          lambda l: l.situacao in LINHAS_DO_PEDIDO)]
        for posicao, (linha_id, valores) in enumerate(linhas):
            chave = linha_id or "novo%d" % posicao
            nome = nome_seguro(valores.get("nome") or "")
            quem = "Dependente %s" % (primeiro_nome_seguro(nome) or posicao + 1)
            retrato["d:%s" % chave] = (quem, "Dependente", nome)
            for campo in CAMPOS_DEPENDENTE:
                retrato["d:%s:%s" % (chave, campo)] = (
                    quem, ROTULOS_DEPENDENTE.get(campo, campo),
                    formatar(campo, valores.get(campo), inteiro))
        return retrato

    def _gz_rc_retrato_proposto(self, dependentes, titular=None, sem_email_motivo=None,
                                autor=None, celular=None):
        """O retrato do pedido como a correção o deixaria (a MESMA validação do site; nada é
        gravado). Recusa (UserError) o que o site recusaria.

        Obra 0811 (N2b): a frase da recusa é a do CANAL de quem digitou — `autor` (a recepção) →
        `CANAL_EQUIPE`; sem autor (o associado corrigindo o pedido devolvido, pela página pública)
        → `CANAL_PAGINA`, a neutra. Nunca fixo. `celular` (O7, só com `autor`): o celular novo; o
        contato que muda entra no retrato (`c:celular`, `c:email`) sem o valor de antes."""
        self.ensure_one()
        registro = self.sudo()
        vals_titular = None
        if titular and registro.tipo == "cadastro":
            vals_titular = registro._gz_validar_titular(
                titular, documentos_depois=True, sem_email_motivo=sem_email_motivo,
                canal=CANAL_EQUIPE if autor else CANAL_PAGINA)
        linhas = []
        atuais = registro.dependente_ids.filtered(lambda l: l.situacao in LINHAS_DO_PEDIDO)
        for dados, vals in registro._gz_validar_dependentes_do_site(
                dependentes if isinstance(dependentes, list) else []):
            linha = None
            try:
                linha = int(dados.get("id")) if dados.get("id") else None
            except (TypeError, ValueError):
                linha = None
            if linha and linha not in atuais.ids:
                raise UserError(_("O pedido mudou nesta página. Recarregue e tente de novo."))
            linhas.append((linha, {c: vals.get(c) for c in CAMPOS_DEPENDENTE}))
        retrato = registro._gz_rc_retrato(titular=vals_titular, linhas=linhas)
        if autor:
            # V4 (conselho V3, ENG-04): a regra ÚNICA do O7 é da adesão — a prévia a chama em modo
            # de simulação (as mesmas recusas, nenhum efeito); a gravação passa por ela de novo
            contato = registro._gz_contato_da_correcao(vals_titular, celular, autor, simular=True)
            for campo, valor in contato.items():
                retrato["c:%s" % campo] = ("Titular", ROTULOS_CONTATO[campo],
                                           celular_para_tela(valor) if campo == "celular"
                                           else valor)
        return retrato

    def _gz_rc_mudancas_propostas(self, dependentes, titular=None, sem_email_motivo=None,
                                  autor=None, celular=None):
        self.ensure_one()
        return diferencas(self._gz_rc_retrato(), self._gz_rc_retrato_proposto(
            dependentes, titular, sem_email_motivo, autor=autor, celular=celular))

    # ── a correção (gancho H6) com a regra de vigência ──────────────────
    def _gz_salvar_edicao(self, dependentes, titular=None, aceite=False, autor=None,
                          sem_email_motivo=None, celular=None):
        self.ensure_one()
        registro = self.sudo()
        if (registro.gz_rc_aditivo or registro.gz_rc_exclusao) and not autor:
            raise UserError(_("Este pedido é um aditivo feito pela recepção. Para mudar alguma "
                              "coisa, fale com a recepção."))
        da_area = bool(autor) and gz_marca(self.env, MARCA_CORRECAO)
        devolvido = bool(registro.gz_rc_devolvido_em) and not autor \
            and registro.estado in ESTADOS_ABERTOS
        if not (da_area or devolvido):
            return super()._gz_salvar_edicao(dependentes, titular=titular, aceite=aceite,
                                             autor=autor, sem_email_motivo=sem_email_motivo,
                                             celular=celular)
        registro._gz_travar_para_o_fato()
        registro.invalidate_recordset()
        antes = registro._gz_rc_retrato()
        propostas = diferencas(antes, registro._gz_rc_retrato_proposto(
            dependentes, titular, sem_email_motivo, autor=autor, celular=celular))
        vivos = registro._gz_termos()
        assinados = vivos.filtered(lambda c: c.estado == "assinado") if propostas else vivos.browse()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_contrato")
        ultimo = self.env.cr.fetchone()[0]
        try:
            with self.env.cr.savepoint():
                if assinados:
                    registro.write({"termo_ids": [(4, c.id) for c in assinados]})
                    assinados.write({"gz_rc_vigencia": "em_substituicao"})
                resultado = super()._gz_salvar_edicao(
                    dependentes, titular=titular, aceite=aceite, autor=autor,
                    sem_email_motivo=sem_email_motivo, celular=celular)
                if not resultado.get("mudou"):
                    raise _SemMudanca()
                novos = registro._gz_termos().filtered(lambda c: c.id > ultimo)
                vivos_novos = novos.filtered(lambda c: not c.envio_erro)
                sem_par = assinados.filtered(lambda a: a._gz_eh_adesao()) \
                    and not vivos_novos.filtered(lambda c: c._gz_eh_adesao())
                if assinados and (not vivos_novos or sem_par):
                    raise UserError(_(
                        "O termo corrigido não pôde ser gerado (confira o modelo do termo e o "
                        "cadastro da unidade). Nada foi mudado: o termo assinado continua "
                        "valendo."))
                registro._gz_rc_ligar_substitutos(novos)
                # obra 0811 (O7): o contato não está no retrato do pedido gravado — as linhas
                # dele vêm da proposta (sem o valor de antes)
                contato = [m for m in propostas if m.get("quem") == "Titular"
                           and m.get("rotulo") in ROTULOS_CONTATO.values()]
                mudancas = (diferencas(antes, registro._gz_rc_retrato()) + contato) or propostas
                contexto = self.env.context
                origem = "recepcao" if da_area else "associado"
                self.env["gz.recepcao.correcao"].sudo().create({
                    "pedido_id": registro.id, "empresa_id": registro.company_id.id,
                    "usuario_id": self.env.uid, "usuario_nome": self.env.user.sudo().name,
                    "origem": origem,
                    "como": (contexto.get("gz_rc_correcao_como") or "")[:200] if da_area else "",
                    "motivo": registro.gz_rc_devolvido_motivo if devolvido else "",
                    "termo_antigo_ids": [(6, 0, vivos.ids)],
                    "termo_novo_ids": [(6, 0, novos.ids)], "mudancas": mudancas})
                valores = {}
                if novos and da_area:
                    # RA1/D13: o código confirmado antes valia para o termo de antes; depois de
                    # uma correção da RECEPÇÃO, o associado confirma um código novo. (Na correção
                    # dele mesmo, o código que ele acabou de confirmar vale.)
                    valores.update(autenticado_em=False, autenticacao_hash=False)
                if devolvido:
                    valores.update(gz_rc_devolvido_em=False, gz_rc_devolvido_por_id=False,
                                   gz_rc_devolvido_motivo=False)
                if valores:
                    registro.write(valores)
                if devolvido:
                    registro.message_post(body=_(
                        "O associado corrigiu pelo link o pedido devolvido pela recepção."),
                        message_type="notification", subtype_xmlid="mail.mt_note",
                        author_id=self.env.ref("base.partner_root").id)
        except _SemMudanca:
            return {"mudou": False}
        return resultado

    # ── o que o associado vê na tela de assinar ─────────────────────────
    def _gz_rc_correcao_para_assinar(self):
        """A correção cujo termo novo é o que a pessoa assina agora (ou vazio)."""
        self.ensure_one()
        termos = self._gz_termos_para_assinar_agora()
        if not termos:
            return self.env["gz.recepcao.correcao"]
        return self.sudo().gz_rc_correcao_ids.filtered(
            lambda c: c.termo_novo_ids & termos and c.mudancas).sorted("id")[-1:]

    def _gz_resumo_para_assinar(self, sessao_valida=False):
        resumo = super()._gz_resumo_para_assinar(sessao_valida=sessao_valida)
        if not resumo.get("assinar"):
            return resumo
        correcao = self._gz_rc_correcao_para_assinar()
        if not correcao:
            return resumo
        registro = self.sudo()
        recepcao = registro._gz_empresa()._gz_adesao_recepcao()
        unidade = recepcao.get("nome") or ""
        mudou = [{"rotulo": ("%s: %s" % (m.get("quem"), m.get("rotulo"))
                             if m.get("quem") and m.get("quem") != "Titular" else m.get("rotulo")),
                  "antes": m.get("antes") or "", "depois": m.get("depois") or ""}
                 for m in correcao.mudancas if isinstance(m, dict)]
        if correcao.origem == "aditivo" and not registro.gz_rc_aditivo:
            # R4: só a exclusão de dependente (o termo de exclusão de sempre)
            texto = _("A recepção da %s registrou a saída de dependente(s) do seu contrato. O "
                      "resto continua igual.") % unidade
            quarentena = registro.titular_vinculo_id.plano_id.quarentena_reinclusao_dias
            nota = _("A saída vale quando você assinar.") + (
                " " + _("Quem sai só pode voltar depois de %s dias, e a volta conta como troca.")
                % quarentena if quarentena else "")
        elif correcao.origem == "aditivo":
            texto = _("A recepção da %s revisou os dados do seu contrato (aditivo). O resto continua "
                      "igual.") % unidade
            nota = _("O contrato atual vale até você assinar este aditivo; a permanência e a "
                     "multa não mudam.")
        elif correcao.origem == "associado":
            texto = _("Estas são as correções que você fez. O resto continua igual.")
            nota = _("O termo anterior vale até você assinar este.")
        else:
            texto = _("A recepção da %s corrigiu o seu cadastro. O resto continua igual.") % unidade
            nota = _("O termo anterior vale até você assinar este.")
        resumo.update(mudou=mudou, mudou_titulo=_("Confira o que mudou"), mudou_texto=texto,
                      mudou_nota=nota)
        if correcao.origem != "associado" and recepcao.get("wa_link"):
            resumo["mudou_aviso"] = {"texto": _("Não pedi esta correção — avisar a recepção"),
                                     "url": recepcao["wa_link"]}
        return resumo

    def _gz_situacao_publica(self, detalhe=False):
        dados = super()._gz_situacao_publica(detalhe=detalhe)
        registro = self.sudo()
        if registro.estado not in ESTADOS_ABERTOS:
            return dados
        if registro.gz_rc_aditivo or registro.gz_rc_exclusao:
            dados["alterar"] = False
            if dados.get("assinar"):
                dados.update(titulo=_("Falta a sua assinatura"), texto=_(
                    "A recepção revisou os dados do seu contrato (aditivo do pedido %s). Confira o "
                    "que mudou e assine: leva 1 minuto. O contrato atual vale até lá.")
                    % registro.name if registro.gz_rc_aditivo else _(
                    "A recepção registrou a saída de dependente(s) do seu contrato (pedido %s). "
                    "Confira e assine: leva 1 minuto. A saída vale quando você assinar.")
                    % registro.name)
        elif registro.gz_rc_devolvido_em:
            texto = _("Para seguir com o seu pedido %s, a recepção pediu uma correção.") \
                % registro.name
            if detalhe and registro.gz_rc_devolvido_motivo:
                texto += " " + registro.gz_rc_devolvido_motivo
            dados.update(titulo=_("A recepção pediu uma correção"),
                         texto=texto + " " + _("Toque em \"Alterar\", corrija e assine de novo. "
                                               "O termo assinado vale até lá."))
        elif dados.get("assinar") and registro._gz_rc_em_substituicao():
            dados.update(texto=_(
                "A recepção corrigiu o seu pedido %s: confira o que mudou e assine de novo (leva 1 "
                "minuto). O termo anterior vale até lá.") % registro.name)
        return dados

    def _gz_linhas_do_resumo(self):
        linhas = super()._gz_linhas_do_resumo()
        registro = self.sudo()
        if not (registro.gz_rc_aditivo or registro.gz_rc_exclusao):
            return linhas
        aditivo = [_("Este aditivo atualiza os dados que a recepção revisou: a mensalidade, a "
                     "permanência mínima e a multa não mudam."),
                   _("O contrato atual vale até você assinar este aditivo.")] \
            if registro.gz_rc_aditivo else []
        if registro.gz_rc_exclusao:
            aditivo.append(_("O termo de exclusão tira do contrato quem a recepção registrou; a "
                             "mensalidade deixa de incluir essas pessoas a partir do próximo "
                             "vencimento. A saída vale quando você assinar."))
        if registro.dependente_ids.filtered(lambda l: l.situacao in LINHAS_DO_PEDIDO):
            return linhas[:1] + aditivo
        return aditivo

    def _gz_mensagem_valores(self, momento, contexto=None):
        valores = super()._gz_mensagem_valores(momento, contexto)
        if self.sudo().gz_rc_aditivo or self.sudo().gz_rc_exclusao:
            valores.update(tipo_pedido=_("contrato"), Tipo_pedido=_("Contrato"))
        return valores


class GzClinicaAdesaoEnvioCorrecao(models.Model):
    _inherit = "gz.clinica.adesao.envio"

    def _gz_por_que_nao_vale(self):
        pedido = self.adesao_id.sudo()
        if pedido and pedido.gz_rc_suspeita_em and self.destinatario == "solicitante":
            # R2-B2: "Não fui eu" — NENHUMA mensagem automática ao número do pedido (antes de
            # qualquer outra regra: a cópia do termo assinado também não sai).
            return self.env._("pedido bloqueado pela recepção (\"Não fui eu\")")
        motivo = super()._gz_por_que_nao_vale()
        if motivo or not pedido:
            return motivo
        if self.momento == "corrigido_recepcao" and self.sudo().search_count([
                ("adesao_id", "=", pedido.id), ("momento", "=", "corrigido_recepcao"),
                ("destinatario", "=", self.destinatario), ("id", ">", self.id),
                ("estado", "not in", ("cancelado",))], limit=1):
            return self.env._("há uma correção mais nova")
        return ""
