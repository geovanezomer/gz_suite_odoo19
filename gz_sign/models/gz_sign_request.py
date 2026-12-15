# -*- coding: utf-8 -*-
"""Pedido de assinatura: o documento e seu ciclo.

**O que dá valor probatório.** Não é o desenho da assinatura — é a
trilha em volta dela: token único por signatário, IP de cada ato, e o
HASH do documento no momento do envio, conferido na assinatura.

Sem o hash, alguém poderia trocar o PDF depois de assinado e ninguém
saberia — e a assinatura passaria a valer para um documento que o
signatário nunca viu.
"""
import base64
import hashlib
import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..isolamento import gz_sign_isolado
from .gz_sign_config import MSG_LINK_PADRAO, gz_sign_formatar

_logger = logging.getLogger(__name__)


class GzSignRequest(models.Model):
    _name = "gz.sign.request"
    _description = "Pedido de assinatura"
    _order = "create_date desc"
    _inherit = ["mail.thread", "mail.activity.mixin"]

    name = fields.Char(
        string="Referência", required=True, copy=False, readonly=True,
        default=lambda s: _("Novo"), tracking=True)

    documento = fields.Binary(
        string="Documento", required=True, attachment=True)
    documento_nome = fields.Char(string="Nome do arquivo")
    documento_hash = fields.Char(
        string="Hash do documento", readonly=True, copy=False,
        help="SHA-256 calculado no envio e conferido a cada assinatura. "
             "Se o arquivo mudou, a assinatura é recusada.")

    assunto = fields.Char(string="Assunto", tracking=True)
    mensagem = fields.Html(
        string="Mensagem ao signatário",
        help="Aparece na tela de assinatura.")

    state = fields.Selection([
        ("rascunho", "Rascunho"),
        ("enviado", "Aguardando assinatura"),
        ("assinado", "Assinado"),
        ("recusado", "Recusado"),
        ("vencido", "Prazo vencido"),
        ("cancelado", "Cancelado"),
    ], string="Situação", default="rascunho", tracking=True, copy=False)

    # A ORIGEM é genérica de propósito: o núcleo não sabe o que é fatura
    # nem consentimento. Quem sabe é o mixin, e é ele que preenche.
    # `index=True` nos dois: o mixin busca por (res_model, res_id) a cada
    # abertura de ficha de empregado ou de consentimento — ver
    # `_compute_gz_sign_dados`. Sem índice é varredura da tabela inteira
    # numa tela que se abre o dia todo.
    res_model = fields.Char(
        string="Modelo de origem", readonly=True, index=True)
    res_id = fields.Integer(
        string="ID de origem", readonly=True, index=True)
    origem_nome = fields.Char(
        string="Origem", compute="_compute_origem_nome")
    # FE3 (19/10/2026, E2-1): `res_model`/`res_id` eram só `readonly` na tela — um pedido avulso
    # criado pelo RPC apontava para o contrato ou o vínculo de outra empresa e, assinado ou
    # cancelado, mexia nele. A origem só recebe o efeito do pedido que é DELA: o que ela aponta
    # (`request_id` do contrato) ou o que nasceu do fluxo dela, marcado aqui, no servidor.
    gz_pela_origem = fields.Boolean(
        string="Criado pela origem", readonly=True, copy=False,
        help="O pedido nasceu do próprio documento de origem (o botão do contrato, do termo, do "
             "aceite…). Só um pedido assim conclui, recusa ou cancela o documento; um pedido "
             "avulso que apenas aponta para ele não mexe nele. Marcado só pelo servidor.")

    signatario_ids = fields.One2many(
        "gz.sign.signer", "request_id", string="Signatários")
    log_ids = fields.One2many(
        "gz.sign.log", "request_id", string="Trilha de auditoria",
        readonly=True)

    documento_assinado = fields.Binary(
        string="Documento assinado", readonly=True, attachment=True)
    documento_assinado_nome = fields.Char(readonly=True)

    ordem_assinatura = fields.Selection([
        ("paralela", "Todos ao mesmo tempo"),
        ("sequencial", "Em sequência, pela ordem"),
    ], string="Ordem de assinatura", default="paralela", required=True,
        help="Em sequência: signatários com a mesma ordem assinam juntos, e o "
             "link do grupo seguinte só sai quando o anterior termina. Ex.: "
             "contratante, depois testemunhas, depois a empresa.")
    data_conclusao = fields.Datetime(
        string="Concluído em", readonly=True, copy=False, index=True,
        help="Quando o último signatário assinou.")
    validade = fields.Date(
        string="Válido até", tracking=True,
        default=lambda s: s._gz_validade_padrao(),
        help="Depois desta data o link deixa de funcionar. Em branco, "
             "não expira.")

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company)

    # Namespace do advisory lock. A forma de DOIS argumentos
    # (`pg_advisory_xact_lock(int4, int4)`) evita colisão com locks de
    # outros modelos que usem o mesmo id — a agenda usa a forma de UM
    # argumento, com chave derivada de hash, e as duas não se cruzam.
    _gz_LOCK_NAMESPACE = 843001

    total_signatarios = fields.Integer(compute="_compute_contagem")
    total_assinados = fields.Integer(compute="_compute_contagem")

    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            estados = [c[2].get("state") for c in vals.get("signatario_ids") or []
                       if isinstance(c, (list, tuple)) and len(c) > 2
                       and isinstance(c[2], dict)]
            self._gz_so_fluxo_interno(vals, estados)
            self._gz_conferir_origem_nova(vals)
        for vals in vals_list:
            # Assinatura que já nasce concluída (a nativa do pedido de
            # venda): sem a data, ficaria fora do Cofre por período.
            if vals.get("state") == "assinado" and \
                    not vals.get("data_conclusao"):
                vals["data_conclusao"] = fields.Datetime.now()
            if vals.get("name", _("Novo")) == _("Novo"):
                vals["name"] = self.env["ir.sequence"].next_by_code(
                    "gz.sign.request") or _("Novo")
        pedidos = super().create(vals_list)
        if not self.env.su:
            pedidos._gz_conferir_criados()
        return pedidos

    def _gz_conferir_criados(self):
        """FE3b (19/10/2026, E3-1): as travas do `create` conferem o pedido CRIADO, não só o `vals`.

        O Odoo acrescenta os `default_<campo>` do contexto (e os `ir.default`) DEPOIS das travas que
        olham o `vals`: por RPC, com `default_res_model`/`default_res_id`/`default_gz_pela_origem`,
        quem só tem o grupo de assinatura criava um pedido "da origem" para o vínculo de outra
        unidade e, assinado, registrava o aceite; com `default_codigo_verificacao`/`default_selado`,
        uma "prova final" num rascunho. Fora do `sudo`, o que nasceu é conferido de novo: prova final
        e estado "assinado" (também dos signatários), a marca "criado pela origem" (só o servidor a
        grava — o `gz.sign.servico` marca DEPOIS de criar) e a escrita na origem."""
        for pedido in self.sudo().with_context(bin_size=True):
            if pedido.state == "assinado" or any(pedido[c] for c in self._GZ_PROVA_FINAL) or \
                    "assinado" in pedido.signatario_ids.mapped("state"):
                self._gz_so_fluxo_interno({"state": "assinado"})
            if pedido.gz_pela_origem:
                self._gz_marca_da_origem_so_no_servidor({"gz_pela_origem": True})
            if pedido.res_model or pedido.res_id:
                self._gz_exigir_escrita_na_origem(pedido.res_model, pedido.res_id)

    @api.depends("signatario_ids.state")
    def _compute_contagem(self):
        for rec in self:
            quem_assina = rec.signatario_ids.filtered(
                lambda s: s.funcao != "copia")
            rec.total_signatarios = len(quem_assina)
            rec.total_assinados = len(quem_assina.filtered(
                lambda s: s.state == "assinado"))

    @api.depends("res_model", "res_id")
    def _compute_origem_nome(self):
        for rec in self:
            registro = rec._gz_origem()
            rec.origem_nome = registro.display_name if registro is not None \
                else ""

    def _gz_origem(self):
        """O registro que pediu a assinatura, em `sudo` — ou `None`.

        Ponto único de leitura da origem: os ganchos (`_gz_avisar_origem`,
        `_gz_sign_entrega_propria`, `_gz_sign_whatsapp`) partem daqui.
        `None` (e não recordset vazio) quando não há origem, o modelo não
        está instalado ou o registro foi apagado — quem chama testa
        `is not None` e nunca confunde "sem origem" com "origem vazia".
        `sudo` porque quem dispara o fluxo pode ser o signatário do portal
        ou a rotina, que não leem o modelo de origem.
        """
        self.ensure_one()
        if not self.res_model or not self.res_id or \
                self.res_model not in self.env:
            return None
        registro = self.env[self.res_model].sudo().browse(self.res_id).exists()
        return registro or None

    # ── de quem é o pedido (FE3, 19/10/2026, E2-1) ───────────────────
    def _gz_origem_reconhecida(self):
        """A origem, quando este pedido É o dela — senão `None` (o pedido conta como avulso).

        É o pedido da origem quando ela aponta para ele (o `request_id` do contrato) ou, na origem
        sem esse campo (o vínculo do convênio, o consentimento, o espelho de ponto), quando ele
        nasceu do fluxo dela (`gz_pela_origem`: `gz.sign.servico` ou um `create` em `sudo`).
        Daqui partem os efeitos na origem (`_gz_avisar_origem`: concluído, recusado, vencido,
        cancelado), a entrega do link e o texto do WhatsApp pela origem. A exibição
        (`origem_nome`) e a empresa do documento (selo) continuam lendo `_gz_origem()`.

        Antes, um pedido avulso criado pelo RPC por um usuário só da FOR, apontando para o termo da
        ICA ou o vínculo de um convênio da MFU, concluía o termo ("assinado") ou o aceite
        ("aceito") ao ser assinado, e, cancelado, desligava o pedido verdadeiro de um contrato."""
        self.ensure_one()
        registro = self._gz_origem()
        if registro is None:
            return None
        campo = registro._fields.get("request_id")
        if campo is not None and campo.type == "many2one" and campo.comodel_name == self._name:
            return registro if registro.request_id == self else None
        return registro if self.sudo().gz_pela_origem else None

    def _gz_exigir_escrita_na_origem(self, modelo, rid, existir=True):
        """Fora do `sudo`, apontar um pedido para um documento exige poder ALTERAR esse documento
        (FE3, E2-1). Os dois vazios: pedido avulso, nada a conferir. `existir=False` (a origem
        de antes, num `write`): origem apagada não impede trocar."""
        if self.env.su or (not modelo and not rid):
            return
        registro = None
        if modelo and rid and modelo in self.env:
            registro = self.env[modelo].browse(rid)
            if not registro.sudo().exists():
                registro = None
        if registro is None:
            if not existir:
                return
            raise UserError(_(
                "A origem informada para o pedido de assinatura não existe (%(m)s, %(i)s).") % {
                "m": modelo or "-", "i": rid or "-"})
        registro.check_access("write")

    def copy_data(self, default=None):
        """A cópia não é o pedido da origem (FE3, E2-1): em `sudo`, o `create` marcaria a cópia
        como "criada pela origem" por ter `res_model`/`res_id` — a marca vai explícita, desligada."""
        vals_list = super().copy_data(default=default)
        if self.env.su:
            for vals in vals_list:
                vals.setdefault("gz_pela_origem", False)
        return vals_list

    def _gz_conferir_origem_nova(self, vals):
        """`create`: a marca "criado pela origem" é do servidor — em `sudo`, o pedido que nasce
        com origem a recebe (o código do servidor é o fluxo dela); fora do `sudo`, ela não é
        aceita e a origem exige permissão de alterá-la. `gz.sign.servico.gz_preparar` marca o que
        cria como o usuário."""
        if self.env.su:
            if vals.get("res_model") and vals.get("res_id") and "gz_pela_origem" not in vals:
                vals["gz_pela_origem"] = True
            return
        self._gz_marca_da_origem_so_no_servidor(vals)
        self._gz_exigir_escrita_na_origem(vals.get("res_model"), vals.get("res_id"))

    def _gz_marca_da_origem_so_no_servidor(self, vals):
        if "gz_pela_origem" in vals and not self.env.su:
            raise AccessError(_(
                "A marca \"criado pela origem\" do pedido de assinatura é gravada só pelo "
                "servidor, no fluxo do documento de origem — nunca pela tela, API ou "
                "importação."))

    # ------------------------------------------------------------------
    #: O que a verificação pública exibe como PROVA. Grava-se só pelo
    #: fluxo interno do módulo (que roda como sistema), nunca pela tela,
    #: API ou importação — auditoria de 23/09/2026: trocar o PDF final
    #: junto com o código de integridade fazia a página pública declarar
    #: "idêntico ao documento assinado" para um arquivo forjado.
    _GZ_PROVA_FINAL = {"documento_assinado", "documento_assinado_nome",
                       "documento_assinado_hash", "selado",
                       "codigo_verificacao"}

    @api.model
    def _gz_validade_padrao(self):
        dias = self.env["gz.sign.config"].gz_ler()["validade_dias"]
        return fields.Date.context_today(self) + timedelta(days=dias) \
            if dias else False

    def _gz_so_fluxo_interno(self, vals, estados_signatarios=()):
        if self.env.is_superuser():
            return
        if self._GZ_PROVA_FINAL & set(vals) or vals.get("state") == \
                "assinado" or "assinado" in estados_signatarios:
            raise UserError(_(
                "Estado de assinatura e documento final só são gravados "
                "pelo próprio processo de assinatura — nunca à mão. É o que "
                "sustenta a verificação pública do documento."))

    def unlink(self):
        # Pedido enviado tem trilha, e a trilha é prova: o banco já
        # recusava (restrict), com um erro técnico. Agora, a explicação.
        if self.filtered(lambda r: r.state != "rascunho"):
            raise UserError(_(
                "Pedido já enviado não se apaga — cancele. A trilha de "
                "auditoria dele é prova e precisa continuar existindo."))
        return super().unlink()

    def write(self, vals):
        """O documento CONGELA no envio.

        O hash é calculado em `action_enviar` e conferido a cada
        assinatura — mas nada impedia trocar o `documento` depois disso
        pela tela. A conferência então recusaria a assinatura de um
        documento legítimo (hash divergente), ou, pior, alguém trocaria
        os dois juntos e a trilha apontaria para outro arquivo.

        Congelar aqui é mais barato que detectar depois: o campo é
        gravável só enquanto o pedido está em rascunho.

        `documento_assinado` fica de fora da regra: ele é ESCRITO pelo
        próprio fluxo, em `_gz_montar_documento_assinado`, depois de o
        estado já ter virado `assinado`.
        """
        self._gz_so_fluxo_interno(vals)
        mudam_de_origem = self._gz_conferir_troca_de_origem(vals)
        protegidos = {"documento", "documento_nome", "documento_hash"}
        # Pedido criado por uma ORIGEM (contrato, termo, aceite, espelho):
        # o documento vem de lá e não se troca aqui, nem em rascunho —
        # senão o contrato ficaria "assinado" apontando para outro PDF.
        # Só o CONTEÚDO (PDF e nome). O código de integridade fica de fora:
        # o próprio "Enviar para assinatura" o grava ao congelar o
        # documento, como a pessoa que clicou — incluí-lo aqui bloqueava o
        # envio manual de todo pedido criado por uma origem.
        conteudo = {"documento", "documento_nome"}
        if conteudo & set(vals) and not self.env.is_superuser():
            da_origem = self.filtered("res_model")
            if da_origem:
                raise UserError(_(
                    "O documento de %s vem do registro de origem (%s). "
                    "Altere lá e gere o pedido de novo.") % (
                    da_origem[0].name, da_origem[0].origem_nome or
                    da_origem[0].res_model))
        if protegidos & set(vals):
            travados = self.filtered(lambda r: r.state != "rascunho")
            if travados:
                raise UserError(_(
                    "O documento destes pedidos já foi enviado para "
                    "assinatura e não pode ser trocado:\n\n%s\n\n"
                    "O hash conferido a cada assinatura é o do arquivo "
                    "enviado. Se o documento mudou, o caminho é cancelar "
                    "e emitir um novo — o que preserva o registro de que "
                    "houve uma versão anterior."
                ) % "\n".join(travados.mapped("name")))
        resultado = super().write(vals)
        if mudam_de_origem and "gz_pela_origem" not in vals:
            # Apontado para outro documento, deixa de ser o pedido "criado pela origem".
            mudam_de_origem.sudo().write({"gz_pela_origem": False})
        return resultado

    def _gz_conferir_troca_de_origem(self, vals):
        """`write`: a marca só pelo servidor; trocar `res_model`/`res_id` fora do `sudo` exige
        poder alterar a origem de antes e a nova (FE3, E2-1). Devolve os pedidos cuja origem
        muda — eles perdem a marca "criado pela origem"."""
        self._gz_marca_da_origem_so_no_servidor(vals)
        if not {"res_model", "res_id"} & set(vals):
            return self.browse()
        mudam = self.browse()
        for rec in self:
            nova = (vals.get("res_model", rec.res_model) or False,
                    vals.get("res_id", rec.res_id) or False)
            if nova == (rec.res_model or False, rec.res_id or False):
                continue
            rec._gz_exigir_escrita_na_origem(rec.res_model, rec.res_id, existir=False)
            rec._gz_exigir_escrita_na_origem(*nova)
            mudam |= rec
        return mudam

    # ------------------------------------------------------------------
    def _gz_calcular_hash(self):
        """SHA-256 do documento como está agora."""
        self.ensure_one()
        if not self.documento:
            return False
        return hashlib.sha256(
            base64.b64decode(self.documento)).hexdigest()

    def _gz_documento_intacto(self):
        """O documento é o mesmo que foi enviado para assinar?

        Pedido sem hash é anterior a esta verificação — não bloqueia,
        mas o log registra que não houve conferência. Bloquear
        retroativamente invalidaria assinaturas legítimas.
        """
        self.ensure_one()
        if not self.documento_hash:
            return True
        return self._gz_calcular_hash() == self.documento_hash

    # ------------------------------------------------------------------
    def action_enviar(self):
        """Congela o documento e abre os links dos signatários."""
        self.ensure_one()
        if not self.signatario_ids:
            raise UserError(_(
                "Informe ao menos um signatário antes de enviar."))
        if not self.documento:
            raise UserError(_("Anexe o documento a ser assinado."))
        sem_contato = self.signatario_ids.filtered(
            lambda s: not s.email and not s.telefone)
        if sem_contato:
            raise UserError(_(
                "Estes signatários não têm e-mail nem telefone, e não há "
                "como entregar o link:\n\n%s"
            ) % "\n".join(sem_contato.mapped("nome")))

        self.documento_hash = self._gz_calcular_hash()
        self.state = "enviado"
        self._gz_log("enviado", notas=_(
            "Documento congelado — hash %s"
        ) % (self.documento_hash or "")[:16])
        # Em sequência, só o primeiro grupo recebe o link agora.
        self._gz_entregar_links(self._gz_grupo_da_vez())
        return True

    def action_reenviar(self):
        """Links NOVOS para quem ainda não assinou, e o e-mail de novo.

        O token é guardado só como hash: o link antigo não se recupera.
        Reenviar gera outro e invalida o anterior — que, até 23/09/2026,
        nunca tinha chegado a ninguém.
        """
        self.ensure_one()
        if self.state not in ("enviado", "vencido"):
            raise UserError(_("Só se reenvia pedido aguardando assinatura."))
        if self.validade and self.validade < fields.Date.context_today(self):
            # O link novo nasceria vencido.
            raise UserError(_(
                "O prazo deste pedido venceu em %s. Ajuste o \"Válido até\" "
                "antes de reenviar.") % self.validade.strftime("%d/%m/%Y"))
        pendentes = self._gz_grupo_da_vez()
        if not pendentes:
            raise UserError(_("Todos os signatários já se manifestaram."))
        if self.state == "vencido":
            self.state = "enviado"
            self._gz_log("enviado", notas=_("Prazo prorrogado até %s.")
                         % self.validade.strftime("%d/%m/%Y"))
        self._gz_entregar_links(pendentes, reenvio=True)
        return True

    def _gz_entregar_links(self, signatarios, reenvio=False, lembrete=False):
        """Gera o token e envia o e-mail NO MESMO INSTANTE.

        **O defeito que isto corrige (23/09/2026).** O `gz_sign` nunca
        enviava e-mail: gerava o token e descartava o valor em claro — que
        só existe no instante da geração, porque é guardado como hash. O
        link não chegava a ninguém, e não havia como recuperá-lo.

        Fila nativa (`send_mail` sem `force_send`): o e-mail sai pelo
        mesmo caminho dos demais da base; `auto_delete` no modelo tira o
        corpo com o link da base depois do envio.

        **A origem pode assumir a entrega (15/10/2026, "uma porta só").**
        Se o registro de origem tem `_gz_sign_entrega_propria(pedido,
        signatarios, reenvio=False, lembrete=False)` e ele devolve
        exatamente `True`, o núcleo NÃO gera token, NÃO manda e-mail nem
        WhatsApp e NÃO carimba `link_enviado_em` — o token só nasce quando
        a origem o pedir (no clique da pessoa). Motivo: gerar o token aqui
        e outro no clique matava o link que acabara de chegar (o token é
        guardado só em hash, um por signatário). Sem `link_enviado_em`, o
        lembrete diário também pula esses signatários. Num lembrete
        assumido pela origem, o contador `lembretes_enviados` sobe como
        subiria aqui: o teto de lembretes continua valendo. Origem sem o
        gancho, ou que devolve qualquer outra coisa: entrega como sempre.
        """
        self.ensure_one()
        # Obra 0811 (BUG-08; ENG-CONTATO §2.12): o link não vai a quem não pode recebê-lo nem
        # usá-lo agora (`_gz_bloqueio`: a pessoa com as mensagens suspensas, ou a origem que segura
        # o termo). Fica na trilha o ato "Link não entregue" com o motivo para a EQUIPE (sem dado
        # da pessoa; não o texto da página); os outros signatários recebem como sempre.
        motivos = {s.id: s._gz_bloqueio(equipe=True) for s in signatarios}
        retidos = signatarios.filtered(lambda s: motivos[s.id])
        for signatario in retidos:
            self._gz_log("retido", signatario=signatario, notas=motivos[signatario.id])
        signatarios -= retidos
        origem = self._gz_origem_reconhecida() if signatarios else None
        if origem is not None and \
                hasattr(origem, "_gz_sign_entrega_propria") and \
                origem._gz_sign_entrega_propria(
                    self, signatarios, reenvio=reenvio,
                    lembrete=lembrete) is True:
            if lembrete:
                for signatario in signatarios:
                    signatario.sudo().lembretes_enviados = \
                        signatario.lembretes_enviados + 1
            self._gz_log("enviado", notas=_(
                "Link entregue pela origem (%(o)s): %(n)s") % {
                "o": origem.display_name or self.res_model,
                "n": ", ".join(signatarios.mapped("nome"))})
            return
        modelo = self.env.ref("gz_sign.mail_template_gz_sign_link",
                              raise_if_not_found=False)
        base = self.get_base_url()
        cfg = self.env["gz.sign.config"].gz_ler()
        entregues, sem_canal, falhas_whatsapp = [], [], []
        algum_email = False
        for signatario in signatarios:
            # Link novo, contador de códigos zerado (teto por link).
            signatario.sudo().codigo_envios = 0
            token = signatario._gz_gerar_token()
            signatario.sudo().write({
                "link_enviado_em": fields.Datetime.now(),
                "lembretes_enviados": signatario.lembretes_enviados + 1
                if lembrete else 0})
            link = "%s/gz/sign/%s" % (base, token)
            canais = []
            if cfg["link_email"] and signatario.email and modelo:
                # Sem `email_layout_xmlid`: o layout de notificação
                # escrevia "Sua Signatário / gz.sign.signer,3" no topo.
                # SEMPRE o e-mail informado no signatário — o modelo
                # nativo preferiria o contato vinculado (`use_default_to`).
                modelo.sudo().with_context(
                    gz_sign_link=link, gz_sign_reenvio=reenvio,
                    gz_sign_lembrete=lembrete,
                ).send_mail(signatario.id, force_send=False, email_values={
                    "email_to": signatario.email,
                    "recipient_ids": [(5, 0, 0)],
                })
                algum_email = True
                canais.append(_("e-mail <%s>") % signatario.email)
            # WhatsApp (24/09/2026): liga/desliga nas Configurações — pode
            # ser o único canal ou ir junto com o e-mail.
            if cfg["link_whatsapp"] and signatario.telefone:
                texto = (_("Lembrete: ") if lembrete else "") + gz_sign_formatar(
                    cfg["msg_link_whatsapp"], MSG_LINK_PADRAO,
                    nome=signatario.nome or "",
                    empresa=self.company_id.name or "",
                    documento=self.assunto or self.name or "", link=link,
                    validade=(_(" (vale até %s)") % self.validade.strftime(
                        "%d/%m/%Y")) if self.validade else "")
                motivos = []
                if self._gz_whatsapp_enviar(signatario.telefone, texto,
                                            "gz_sign_link", motivos=motivos):
                    canais.append(
                        _("WhatsApp EM MODO TESTE — foi para o número de "
                          "teste, não para o signatário")
                        if "__modo_teste__" in motivos else _("WhatsApp"))
                else:
                    falhas_whatsapp.append("%s (%s): %s" % (
                        signatario.nome, signatario.telefone,
                        "; ".join(motivos) or _("não enviado")))
            if canais:
                entregues.append("%s (%s)" % (signatario.nome,
                                              ", ".join(canais)))
            else:
                sem_canal.append(signatario.nome)
        if algum_email:
            # A FILA NÃO SE ACORDA SOZINHA (Odoo 19): criar `mail.mail` não
            # aciona o "Email Queue Manager", que roda de hora em hora.
            # `_trigger` é o mecanismo nativo: a fila roda em seguida.
            self.env.ref("mail.ir_cron_mail_scheduler_action")._trigger()
        if entregues:
            self._gz_log("enviado", notas=(
                _("Link reenviado a: %s") if reenvio
                else _("Link enviado a: %s")) % "; ".join(entregues))
        if falhas_whatsapp:
            self._gz_log("enviado", notas=_(
                "WhatsApp NÃO enviado a: %s") % " | ".join(falhas_whatsapp))
        if sem_canal:
            self._gz_log("enviado", notas=_(
                "Link NÃO entregue (sem canal disponível): %s. Cadastre o "
                "e-mail ou o telefone e use \"Reenviar\".") % ", ".join(
                sem_canal))

    def action_cancelar(self):
        self.ensure_one()
        if self.state == "assinado":
            raise UserError(_(
                "Este documento já foi assinado. Cancelar apagaria uma "
                "assinatura que existe — se o documento perdeu validade, "
                "registre na observação e emita um novo."))
        self.state = "cancelado"
        self._gz_log("cancelado")
        # A origem precisa saber (auditoria 24/09/2026): o contrato ficava
        # "em assinatura" para sempre quando o pedido era cancelado aqui.
        # FE2 (varredura de contextos): "cancelado pela origem" só vale no servidor (`sudo`,
        # o contrato que cancela o próprio pedido) — vindo do RPC, a origem é avisada.
        if not (self.env.su and self.env.context.get("gz_cancelado_pela_origem")):
            self._gz_avisar_origem("_gz_sign_cancelado")

    def action_reabrir(self):
        """Volta a rascunho — SEM levar assinaturas para outra versão.

        **Auditoria 23/09/2026 (CRÍTICA).** A reabertura preservava o
        estado dos signatários. Em rascunho o documento pode ser trocado;
        reenviado, quem já tinha assinado a versão antiga aparecia como
        tendo assinado a NOVA — no PDF final, na trilha e na verificação
        pública. E quem tinha recusado continuava recusado e não assinava
        mais.

        Com alguma assinatura feita, não se reabre: a versão assinada é
        prova. O caminho é cancelar e emitir um pedido novo. Sem
        assinatura, todos voltam a "pendente", do zero.
        """
        self.ensure_one()
        # Botão: o acesso é conferido antes do `sudo` que zera os signatários (varredura de RPC
        # da auditoria de 16/10/2026 — o `call_kw` do Odoo 19 não confere acesso aos ids).
        self.check_access("write")
        if self.state == "assinado":
            raise UserError(_("Documento assinado não volta a rascunho."))
        assinados = self.signatario_ids.filtered(
            lambda s: s.state == "assinado")
        if assinados:
            raise UserError(_(
                "%s já assinou esta versão do documento. Reabrir permitiria "
                "trocar o documento e levar essa assinatura para outro "
                "texto. Cancele este pedido e emita um novo."
            ) % ", ".join(assinados.mapped("nome")))
        self.signatario_ids.sudo().write({
            "state": "pendente", "motivo_recusa": False,
            "token_hash": False, "token_expira": False,
            "codigo_confirmado": False, "aberto_em": False,
            "confirmado_telefone": False, "confirmado_email": False,
            "codigo_enviado_telefone": False, "codigo_enviado_email": False,
            "codigo_canais": False, "confirmado_canais": False,
            "documento_aberto": False, "user_agent": False, "prova_envio": False,
        })
        self.state = "rascunho"
        self._gz_log("reaberto", notas=_(
            "Reaberto para edição; signatários voltaram a pendente e os "
            "links anteriores deixaram de valer."))

    # ------------------------------------------------------------------
    def _gz_log(self, acao, signatario=None, notas=None, ip=None):
        """Registra um ato na trilha.

        `sudo` porque o signatário do portal não tem direito de escrita
        em nada — e é justamente o ato dele que mais precisa ficar
        registrado.
        """
        self.ensure_one()
        return self.env["gz.sign.log"].sudo().create({
            "request_id": self.id,
            "signer_id": signatario.id if signatario else False,
            "acao": acao,
            "ip": ip or "",
            "nome": (signatario.nome if signatario
                     else self.env.user.name),
            "notas": notas or "",
        })

    def _gz_verificar_todos_assinaram(self):
        """Fecha o pedido quando o último signatário se manifesta.

        **A trava, e por que ela é necessária.** A verificação lê os
        signatários e decide. Com dois assinando ao mesmo tempo — o que
        acontece justamente em contrato de trabalho, onde empregado e
        empresa recebem o link juntos —, cada transação enxerga a outra
        como pendente:

            T1: BEGIN                      T2: BEGIN
            T1: grava assinatura de A
                                           T2: grava assinatura de B
            T1: pendentes? → B             (ainda não commitado)
                                           T2: pendentes? → A
            T1: retorna sem fechar         T2: retorna sem fechar
            T1: COMMIT                     T2: COMMIT

        Resultado: todos assinaram e o pedido fica `enviado` PARA SEMPRE.
        O documento assinado nunca é montado, a origem nunca é avisada, e
        nada em tela indica o que houve — quem olhar vê "aguardando
        assinatura" com dois de dois assinados.

        `pg_advisory_xact_lock` pelo id do pedido serializa só quem
        disputa o MESMO pedido; dois contratos diferentes não esperam um
        pelo outro. O lock morre com a transação, inclusive em erro — não
        há órfão a limpar.

        É o mesmo desenho de `gz_clinica/models/consulta_concorrencia.py`,
        que resolveu o caso equivalente na agenda.
        """
        self.ensure_one()
        # ANTES da leitura: travar depois seria travar tarde.
        self.env.cr.execute(
            "SELECT pg_advisory_xact_lock(%s, %s)",
            (self._gz_LOCK_NAMESPACE, self.id))
        # O estado pode ter mudado enquanto esperávamos o lock — quem
        # veio antes talvez já tenha fechado o pedido.
        self.invalidate_recordset(["state"])
        if self.state != "enviado":
            return
        pendentes = self.signatario_ids.filtered(
            lambda s: s.state not in ("assinado", "recusado")
            and s.funcao != "copia")
        recusou = self.signatario_ids.filtered(lambda s: s.state == "recusado")
        if recusou and (not pendentes or
                        self.ordem_assinatura == "sequencial"):
            # Em sequência, uma recusa encerra: os grupos seguintes não
            # chegam a receber o link de um documento que não fecha.
            self.state = "recusado"
            self._gz_log("recusado")
            self._gz_avisar_origem("_gz_sign_recusado")
            return
        if pendentes:
            if self.ordem_assinatura == "sequencial":
                # O grupo terminou? O seguinte recebe o link agora.
                proximos = self._gz_grupo_da_vez().filtered(
                    lambda s: not s.token_hash)
                if proximos:
                    self._gz_entregar_links(proximos)
            return
        self.state = "assinado"
        self.data_conclusao = fields.Datetime.now()
        self._gz_montar_documento_assinado()
        self._gz_log("concluido")
        # DENTRO da trava e DEPOIS do PDF final: sai uma vez só, e sempre
        # com o documento completo.
        self._gz_enviar_conclusao()
        self._gz_avisar_origem()

    def _gz_enviar_conclusao(self):
        """Cópia final assinada para cada signatário (23/09/2026).

        Um e-mail por pessoa, no e-mail INFORMADO no signatário (mesma
        regra do link: o modelo nativo mandaria para o contato vinculado)
        e sem expor o endereço dos outros. O PDF vai anexo — é a prova de
        quem assinou. Falha aqui não pode desfazer a conclusão: o
        documento está assinado, e o envio é reenviável.
        """
        self.ensure_one()
        if not self.env["gz.sign.config"].gz_ler()["copia_conclusao"]:
            return False
        modelo = self.env.ref("gz_sign.mail_template_gz_sign_concluido",
                              raise_if_not_found=False)
        # Obra 0811 (BUG-08): a cópia não vai a quem está com as mensagens suspensas.
        destino = self.signatario_ids.filtered(
            lambda s: s.email and (s.state == "assinado" or
                                   s.funcao == "copia") and s._gz_recebe_mensagens())
        if not (modelo and destino and self.documento_assinado):
            return False
        # FN6: `gz_sign_isolado` — o e-mail que falha (inclusive por erro de banco) desfaz só o
        # envio; concorrência sobe para o Odoo repetir (a assinatura e a cópia saem juntas).
        with gz_sign_isolado(self.env.cr, _logger,
                             "GZ Sign: e-mail de conclusão falhou no pedido %s",
                             self.name) as isolado:
            anexo = self.env["ir.attachment"].sudo().create({
                "name": self.documento_assinado_nome
                or "%s_assinado.pdf" % (self.name or "documento"),
                "datas": self.documento_assinado,
                "mimetype": "application/pdf",
                "res_model": self._name, "res_id": self.id,
            })
            for signatario in destino:
                modelo.sudo().with_context(
                    gz_sign_nome=signatario.nome,
                ).send_mail(self.id, force_send=False, email_values={
                    "email_to": signatario.email,
                    "recipient_ids": [(5, 0, 0)],
                    "attachment_ids": [(4, anexo.id)],
                })
            self.env.ref("mail.ir_cron_mail_scheduler_action")._trigger()
            self._gz_log("concluido", notas=_(
                "Cópia assinada enviada por e-mail a: %s") % ", ".join(
                destino.mapped("email")))
        # a assinatura vale; o e-mail não
        return isolado.erro is None

    def action_enviar_copia(self):
        """Reenvia a cópia assinada — para quem apagou ou não recebeu."""
        self.ensure_one()
        self.check_access("write")       # antes do anexo e dos e-mails em `sudo`
        if self.state != "assinado":
            raise UserError(_("A cópia só existe depois que todos assinam."))
        return self._gz_enviar_conclusao()

    def _gz_grupo_da_vez(self):
        """Quem pode assinar agora. Em paralelo, todos os pendentes; em
        sequência, os pendentes com a menor ordem."""
        self.ensure_one()
        pendentes = self.signatario_ids.filtered(
            lambda s: s.state in ("pendente", "visualizado")
            and s.funcao != "copia")
        if self.ordem_assinatura != "sequencial" or not pendentes:
            return pendentes
        menor = min(pendentes.mapped("sequence"))
        return pendentes.filtered(lambda s: s.sequence == menor)

    def _gz_avisar_origem(self, gancho="_gz_sign_concluido"):
        """Devolve o resultado ao registro que pediu a assinatura.

        O núcleo não sabe o que fazer com uma fatura assinada — quem
        sabe é o modelo de origem, pelo mixin.
        """
        self.ensure_one()
        registro = self._gz_origem_reconhecida()
        if registro is None and self._gz_origem() is not None:
            # FE3 (E2-1): aponta para um documento, mas não é o pedido dele — não o toca.
            _logger.info("GZ Sign: %s aponta para %s,%s mas não é o pedido dele: a origem não "
                         "recebe %s.", self.name, self.res_model, self.res_id, gancho)
            return
        if registro is not None and hasattr(registro, gancho):
            # A origem falhar não pode desfazer a assinatura, que já ocorreu e está registrada.
            # FN6 (2110b): o gancho roda num savepoint (`gz_sign_isolado`). Antes, um erro de
            # BANCO no gancho era engolido com a transação abortada e a assinatura terminava em
            # "current transaction is aborted"; agora só o que o gancho fez é desfeito. Erro de
            # concorrência (serialização, deadlock, trava) sobe: o Odoo repete a requisição.
            with gz_sign_isolado(self.env.cr, _logger,
                                 "GZ Sign: origem %s,%s falhou ao receber %s",
                                 self.res_model, self.res_id, gancho) as isolado:
                getattr(registro, gancho)(self)
            if isolado.erro is not None:
                self._gz_registrar_origem_falhou(gancho)

    def _gz_registrar_origem_falhou(self, gancho):
        """Nota no pedido quando a origem não registrou o efeito (FN6): o pedido mudou de
        situação aqui, mas o documento de origem ficou como estava — alguém precisa conferir.
        Isolada também: a nota que falha não desfaz nada."""
        efeito = {"_gz_sign_concluido": self.env._("a conclusão da assinatura"),
                  "_gz_sign_recusado": self.env._("a recusa"),
                  "_gz_sign_cancelado": self.env._("o cancelamento"),
                  "_gz_sign_vencido": self.env._("o fim do prazo")}.get(gancho, gancho)
        with gz_sign_isolado(self.env.cr, _logger,
                             "GZ Sign: nota de origem sem efeito falhou em %s", self.name):
            self.sudo().message_post(subtype_xmlid="mail.mt_note", body=self.env._(
                "%(o)s não registrou %(e)s deste pedido (o erro ficou no registro do servidor). "
                "Confira o documento de origem.",
                o=self.origem_nome or self.env._("O documento de origem"), e=efeito))
