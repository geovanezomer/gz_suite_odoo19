# -*- coding: utf-8 -*-
"""Cancelar o titular fecha tudo o que estava aberto (obra 2011, onda 2, O2A — C7/BUG-04, D3, S2).

**O furo (C7 / BUG-04 / ENG-7 / ODO-9).** A cascata do cancelamento (`_gz_desativar_dependentes`)
desligava só os dependentes ATIVOS. Ficavam pendurados: quem estava "aguardando aprovação" na
família, o pedido aberto do site ou do balcão, o aditivo e a exclusão esperando a assinatura. Numa
readesão, voltavam a valer (o pedido velho aprovava gente no contrato novo; o pendente velho
contava no limite do plano), e quem aguardava não ficava livre.

**Agora, por QUALQUER caminho que desliga o titular** (assistente "Cancelar contrato", termo de
cancelamento do balcão, remessa da cooperativa, RPC), dentro da mesma trava da família
(`_gz_travar_familia`, onda 1):

* quem estava "aguardando aprovação" é SOLTO: deixa de aguardar (o vínculo inativo fica no
  histórico) e fica livre — pode entrar como dependente de outro titular ou virar titular
  (esclarecimento do dono, 24/11/2026). A situação computada `gz_situacao_familia` diz isso ao
  balcão;
* o que estava ABERTO da família (pedido, aditivo, exclusão e inclusão por assinar) é encerrado
  com o motivo "contrato cancelado" — nada se apaga: estado final + nota. Cada módulo encerra o que
  é seu pelo gancho `_gz_encerrar_abertos_da_familia` (a ponte dos termos, o site, o balcão);
* D3: as consultas MARCADAS (futuras) de quem perde o convênio passam a particular (o padrão), ou
  são desmarcadas se a família escolheu assim no cancelamento (`gz_aplicar_escolhas_consultas`);
  a escolha fica gravada na consulta.

S2 (popup do dono, 24/11): `gz_previa_cancelamento` devolve o texto "o que vai acontecer",
calculado no servidor, que o assistente "Cancelar contrato" e o balcão mostram antes do Sim/Não.
"""
from odoo import _, api, fields, models
from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

#: D3: a escolha por consulta marcada de quem perde o convênio (padrão: manter como particular)
ESCOLHAS_CONSULTA = [("particular", "Manter como particular"), ("desmarcar", "Desmarcar")]

#: a situação do vínculo para o balcão (esclarecimento do dono, 24/11/2026)
SITUACOES_FAMILIA = [
    ("ativo", "Ativo"),
    ("aguardando", "Aguardando aprovação"),
    ("sem_titular", "Sem titular — pode entrar como dependente de outro titular ou virar titular"),
    ("inativo", "Inativo"),
]


class EscolhasConsultas(frozenset):
    """Os ids das consultas que a família pediu para DESMARCAR, postos no contexto pelo SERVIDOR
    (o assistente "Cancelar contrato", o termo de cancelamento do balcão) para a cascata usar. É
    uma classe própria: o JSON de uma RPC não a produz, então o que o cliente mandar na mesma chave
    não desmarca nada (a mesma ideia da sentinela `MARCA`). E só valem as consultas que a própria
    cascata acha (`_gz_consultas_da_saida`)."""

    __slots__ = ()


#: a chave do contexto com as `EscolhasConsultas`
CHAVE_DESMARCAR = "gz_consultas_desmarcar"


def desmarcar_do_servidor(env):
    """As consultas a desmarcar postas pelo servidor (vazio para qualquer outro valor)."""
    valor = env.context.get(CHAVE_DESMARCAR)
    return valor if isinstance(valor, EscolhasConsultas) else frozenset()


def _moeda(valor):
    """R$ no formato brasileiro (1.234,56)."""
    texto = "%.2f" % (valor or 0.0)
    inteiro, centavos = texto.split(".")
    negativo = inteiro.startswith("-")
    inteiro = inteiro.lstrip("-")
    grupos = []
    while len(inteiro) > 3:
        grupos.insert(0, inteiro[-3:])
        inteiro = inteiro[:-3]
    grupos.insert(0, inteiro)
    return "%sR$ %s,%s" % ("-" if negativo else "", ".".join(grupos), centavos)


class PacienteConvenioCancelamentoFamilia(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_situacao_familia = fields.Selection(
        SITUACOES_FAMILIA, string="Situação na família",
        compute="_compute_gz_situacao_familia",
        help="Sem titular: a pessoa saiu junto com o titular (cancelamento) ou o pedido dela foi "
             "encerrado. Está livre: pode entrar como dependente de outro titular ou virar "
             "titular. Enquanto isso, não usa o convênio.")
    gz_situacao_familia_texto = fields.Char(
        string="Situação (texto)", compute="_compute_gz_situacao_familia")

    @api.depends("ativo", "aguardando_aprovacao", "tipo_titularidade", "titular_id",
                 "paciente_id", "convenio_id")
    def _compute_gz_situacao_familia(self):
        pessoas = [i for i in (self.paciente_id | self.titular_id).ids if isinstance(i, int)]
        ativos = self.sudo().search(
            [("paciente_id", "in", pessoas), ("ativo", "=", True)]) if pessoas else self.browse()
        ativa_no_convenio = {(v.paciente_id.id, v.convenio_id.id) for v in ativos}
        titular_ativo = {(v.paciente_id.id, v.convenio_id.id) for v in ativos
                         if v.tipo_titularidade == "titular"}
        rotulos = dict(SITUACOES_FAMILIA)
        for vinculo in self:
            if vinculo.ativo:
                situacao = "ativo"
            elif vinculo.aguardando_aprovacao:
                situacao = "aguardando"
            elif vinculo.tipo_titularidade == "dependente" \
                    and (vinculo.paciente_id.id, vinculo.convenio_id.id) not in ativa_no_convenio \
                    and (vinculo.titular_id.id, vinculo.convenio_id.id) not in titular_ativo:
                situacao = "sem_titular"
            else:
                situacao = "inativo"
            vinculo.gz_situacao_familia = situacao
            vinculo.gz_situacao_familia_texto = rotulos[situacao]

    # ------------------------------------------------------------------
    # A cascata: o titular saiu → nada da família fica pendurado
    # ------------------------------------------------------------------
    def _gz_desativar_dependentes(self):
        """C7: além de desligar os dependentes ativos (o `super`), solta os pendentes, encerra o
        que estava aberto e põe as consultas marcadas de quem perdeu o convênio como particulares
        (D3, o padrão). Quem perde o convênio é lido ANTES da cascata, dentro da trava da família."""
        perdem = {}
        for titular in self:
            titular._gz_travar_familia(titular.paciente_id, titular.convenio_id)
            perdem[titular.id] = titular | titular.sudo()._gz_vinculos_familia(
                titular.paciente_id, titular.convenio_id)
        resultado = super()._gz_desativar_dependentes()
        for titular in self:
            titular._gz_fechar_familia_cancelada(perdem[titular.id])
        return resultado

    @api.private
    def _gz_fechar_familia_cancelada(self, perdem):
        """O titular `self` acabou de sair. `perdem`: os vínculos que perderam o convênio (o titular
        e os dependentes que estavam ativos). Devolve {"encerrados": frases, "consultas": as
        consultas marcadas que mudaram} (O5A: o "Desfazer cancelamento" guarda o que a cascata fez)."""
        self.ensure_one()
        motivo = self._gz_motivo_contrato_cancelado()
        encerrados = self.sudo()._gz_encerrar_abertos_da_familia(motivo)
        consultas = self._gz_consultas_da_saida(perdem)
        self.gz_aplicar_escolhas_consultas(consultas, desmarcar_do_servidor(self.env))
        if encerrados or consultas:
            partes = []
            if encerrados:
                partes.append(_("Encerrado (%(m)s): %(o)s.") % {
                    "m": motivo, "o": "; ".join(encerrados)})
            if consultas:
                desmarcadas = consultas.filtered(
                    lambda c: c.gz_saida_convenio_escolha == "desmarcar")
                partes.append(_("Consultas marcadas: %(p)s mantida(s) como particular, "
                                "%(d)s desmarcada(s).") % {
                    "p": len(consultas) - len(desmarcadas), "d": len(desmarcadas)})
            self.paciente_id.sudo().with_context(gz_registro_clinico=True).message_post(
                body=" ".join(partes), subtype_xmlid="mail.mt_note")
        return {"encerrados": encerrados, "consultas": consultas}

    @api.private
    def _gz_motivo_contrato_cancelado(self):
        self.ensure_one()
        return _("contrato cancelado — titular %s") % (self.sudo().paciente_id.name or "")

    @api.private
    def _gz_pendentes_da_familia(self):
        """Os dependentes AGUARDANDO APROVAÇÃO nesta família (inativos)."""
        self.ensure_one()
        titular = self.sudo()
        return titular._gz_vinculos_familia(
            titular.paciente_id, titular.convenio_id, incluir_pendentes=True).filtered(
            lambda v: v.aguardando_aprovacao and not v.ativo)

    # ── o gancho: cada módulo lista e encerra o que é seu ─────────────
    @api.private
    def _gz_abertos_da_familia(self):
        """O que está ABERTO nesta família e o cancelamento encerra: uma frase por item (a prévia
        do S2). Aqui, os dependentes aguardando aprovação; a ponte dos termos, o site e o balcão
        acrescentam os seus (pedido, aditivo, exclusão, inclusão por assinar)."""
        self.ensure_one()
        return [_("inclusão de %s aguardando aprovação") % (v.paciente_id.name or "")
                for v in self._gz_pendentes_da_familia()]

    @api.private
    def _gz_encerrar_abertos_da_familia(self, motivo, vinculos=None):
        """Encerra o que `_gz_abertos_da_familia` lista (chamado na cascata, em `sudo`). Nada se
        apaga: estado final + nota. Devolve uma frase por item encerrado.

        `vinculos` (E5, obra ARQ F3, decisão R2 do coordenador): encerra SÓ o que toca estas
        pessoas (a que mudou de família: o termo de saída dela, gerado antes, perdeu o sentido);
        vazio = a família inteira (o cancelamento).

        Aqui: solta quem aguardava (o vínculo deixa de aguardar e fica inativo, no histórico — a
        aprovação já não o liga e o plano não o conta). A pessoa fica livre."""
        self.ensure_one()
        pendentes = self._gz_pendentes_da_familia()
        if vinculos is not None:
            pendentes &= vinculos
        frases = []
        for vinculo in pendentes:
            vinculo.sudo().write({"aguardando_aprovacao": False})
            vinculo.paciente_id.sudo().with_context(gz_registro_clinico=True).message_post(
                body=_("Inclusão na família de %(t)s (%(c)s) encerrada: %(m)s. Está livre: pode "
                       "entrar como dependente de outro titular ou virar titular.") % {
                    "t": self.sudo().paciente_id.name or "",
                    "c": self.sudo().convenio_id.display_name or "", "m": motivo},
                subtype_xmlid="mail.mt_note")
            frases.append(_("inclusão de %s (aguardando aprovação) solta") % (
                vinculo.paciente_id.name or ""))
        return frases

    # ------------------------------------------------------------------
    # D3: as consultas marcadas de quem perde o convênio
    # ------------------------------------------------------------------
    @api.private
    def _gz_consultas_da_saida(self, perdem=None):
        """As consultas AGENDADAS, de agora em diante, das pessoas que perdem o convênio, marcadas
        por ESTE convênio (as particulares e as de outro convênio não mudam). Todas as unidades.
        `perdem`: os vínculos que saem (padrão: o titular e os dependentes ativos)."""
        self.ensure_one()
        titular = self.sudo()
        if perdem is None:
            perdem = titular | titular._gz_vinculos_familia(titular.paciente_id,
                                                            titular.convenio_id)
        pessoas = perdem.sudo().paciente_id
        if not pessoas:
            return self.env["gz.clinica.consulta"].sudo()
        return self.env["gz.clinica.consulta"].sudo().search([
            ("paciente_id", "in", pessoas.ids), ("estado", "=", "agendada"),
            ("data_hora", ">=", fields.Datetime.now()),
            ("convenio_id", "=", titular.convenio_id.id)], order="data_hora")

    @api.private
    def gz_aplicar_escolhas_consultas(self, consultas, desmarcar=()):
        """D3: grava a escolha de cada consulta marcada do cancelamento deste contrato (`self`, o
        titular). `desmarcar`: ids das que a família pediu para desmarcar; as outras ficam como
        PARTICULAR (o padrão: perdem o convênio, continuam pacientes). Só valem as consultas
        agendadas — quem chama passa as de `_gz_consultas_da_saida`, lidas ANTES do cancelamento."""
        self.ensure_one()
        desmarcar = set(desmarcar or ())
        nome = self.sudo().paciente_id.name or ""
        for consulta in consultas.sudo():
            if consulta.estado != "agendada":
                continue
            if consulta.id in desmarcar:
                consulta.gz_cancelar(
                    "outro", canal=False, quem="paciente",
                    observacao=_("Convênio cancelado (contrato de %s): a família pediu para "
                                 "desmarcar.") % nome)
                escolha = "desmarcar"
            else:
                if consulta.convenio_id:
                    consulta.write({"convenio_id": False})
                escolha = "particular"
            if consulta.gz_saida_convenio_escolha == escolha \
                    and consulta.gz_saida_convenio_vinculo_id == self:
                continue
            consulta.write({"gz_saida_convenio_escolha": escolha,
                            "gz_saida_convenio_vinculo_id": self.id})
            if escolha == "particular":
                consulta.message_post(body=_(
                    "Convênio cancelado (contrato de %s): a consulta continua marcada, como "
                    "PARTICULAR.") % nome, subtype_xmlid="mail.mt_note")

    # ------------------------------------------------------------------
    # S2: "o que vai acontecer", calculado no servidor
    # ------------------------------------------------------------------
    @api.private
    def _gz_motivo_sem_multa(self, data=None, isentar_multa=False):
        """Por que o cancelamento sai sem multa (a frase do S2)."""
        self.ensure_one()
        vinculo = self.sudo()
        dia = fields.Date.to_date(data) if data else hoje_da_unidade(self.env)   # ARQ-1
        if isentar_multa:
            if self.env["gz.clinica.reajuste"].sudo().gz_janela_sem_multa(
                    vinculo.convenio_id, dia):
                return _("discordância do reajuste, dentro da janela")
            return _("isenção do gestor")
        if vinculo._gz_janela_desistencia(dia)["dentro"]:
            return _("dentro dos 7 dias da desistência")
        if "aceite_estado" in vinculo._fields and vinculo.aceite_estado != "aceito":
            return _("contrato sem aceite registrado")
        plano = vinculo.plano_id
        if not (plano and plano.permanencia_meses and plano.multa_modelo != "nenhuma"):
            return _("o plano não tem multa de permanência")
        if not vinculo.gz_permanencia_ate or dia >= vinculo.gz_permanencia_ate:
            return _("permanência mínima cumprida")
        return _("a multa calculada é zero")

    @api.private
    def gz_previa_cancelamento(self, data=None, isentar_multa=False):
        """S2: o que o cancelamento deste contrato (o titular, ativo) vai fazer — nada é gravado.

        {"texto", "titular", "dependentes" (nomes), "multa", "sem_multa_porque",
         "consultas" (gz.clinica.consulta), "abertos" (frases), "pendentes" (vínculos)}"""
        self.ensure_one()
        titular = self.sudo()
        dependentes = titular._gz_vinculos_familia(titular.paciente_id, titular.convenio_id)
        if isentar_multa:
            multa = 0.0
        else:
            multa = titular.gz_calcular_multa(data)[0] or 0.0
        porque = "" if multa else titular._gz_motivo_sem_multa(data, isentar_multa)
        consultas = titular._gz_consultas_da_saida(titular | dependentes)
        abertos = titular._gz_abertos_da_familia()
        nomes = [n for n in dependentes.paciente_id.mapped("name") if n]
        partes = [_("Contrato de %s encerra") % (titular.paciente_id.name or "")]
        if nomes:
            partes.append(_("saem junto %(n)s dependente(s): %(nomes)s") % {
                "n": len(nomes), "nomes": ", ".join(nomes)})
        else:
            partes.append(_("nenhum dependente ativo sai junto"))
        partes.append(_("multa %s") % _moeda(multa) if multa
                      else _("sem multa porque %s") % porque)
        partes.append(_("%s consulta(s) marcada(s)") % len(consultas))
        partes.append(_("pedidos abertos encerrados: %s") % len(abertos))
        texto = " · ".join(partes)
        return {"texto": texto, "titular": titular.paciente_id.name or "",
                "dependentes": nomes, "multa": multa, "sem_multa_porque": porque,
                "consultas": consultas, "abertos": abertos,
                "pendentes": titular._gz_pendentes_da_familia()}


class ConsultaSaidaConvenio(models.Model):
    """D3: a escolha gravada na consulta marcada de quem perdeu o convênio."""
    _inherit = "gz.clinica.consulta"

    gz_saida_convenio_escolha = fields.Selection(
        [("particular", "Mantida como particular"), ("desmarcar", "Desmarcada")],
        string="Convênio cancelado", readonly=True, copy=False,
        help="O contrato do convênio foi cancelado depois de esta consulta ser marcada: a família "
             "escolheu mantê-la como particular (o padrão) ou desmarcá-la.")
    gz_saida_convenio_vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", string="Contrato cancelado", readonly=True, copy=False,
        help="O contrato (vínculo do titular) cujo cancelamento levou a esta escolha.")
