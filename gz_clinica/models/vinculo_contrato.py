# -*- coding: utf-8 -*-
"""O contrato aplicado no vínculo — ver `plano_comercial.py`.

A TRAVA FICA NO MODELO. A recepção inclui e exclui dependente direto na
lista editável do cadastro, ligando e desligando "Ativo". Regra que só
existisse num assistente seria contornada pelo caminho mais curto.
"""
import logging

import pytz

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade
from odoo.addons.gz_base.models.gz_extensao import gz_despacho

from .familia_frases import frase_troca_sem_vaga, recusa
from .familia_frases import reais as _moeda_texto
from .familia_trava import TRAVA_FAMILIA
from .gz_marcas import MARCA, gz_marca

_logger = logging.getLogger(__name__)

#: CDC art. 49: a desistência em até 7 dias da assinatura é sem multa (CLI-5; a mesma conta da
#: Gestão de Contratos, `gz_portal_recepcao/models/desistencia.py`)
DIAS_DESISTENCIA = 7
#: a chave da trava por família (`_gz_travar_familia`): mora em `familia_trava.TRAVA_FAMILIA`
#: C4 / SEG-3 (D7, dono: "isenção de multa só o gestor"): a marca do SERVIDOR (a sentinela `MARCA`)
#: com que um caminho que JÁ conferiu a isenção chama `gz_cancelar_contrato(isentar_multa=True)` —
#: a Gestão de Contratos (`gz_portal_recepcao`, termo de saída: os 7 dias com a data provada pelo
#: servidor, ou a multa que vai à conferência do gestor, V4). Do cliente não vale (`_gz_marca`).
MARCA_ISENCAO = "gz_isencao_conferida"
#: Decisão 6 do dono (15/12, F3 etapa 3c): a saída pelo termo cobra a multa do DIA DO PEDIDO (a
#: geração do termo), não a do dia da assinatura. Marca do servidor + o dia (`gz_multa_dia`).
MARCA_DIA_DO_PEDIDO = "gz_multa_do_pedido"


def regra_troca(exclusoes, trocas, saem, entram, maximo):
    """R3 (obra ARQ F3, E2): A fórmula ÚNICA da troca — a da gravação (`_gz_incluir_dependente`, uma
    entrada por vez) e a da prévia (`gz_previa_entrada`, N saem e M entram). Devolve
    `(trocas_novas, a_mais)`: quantas das `entram` contam como troca ("no lugar" de uma saída do
    período, dentro do limite do plano) e quantas ficariam no lugar de alguém mas o plano já não
    tem troca — S1 (sabatina do dono, 06/12): essas NÃO são recusadas, entram como inclusão a mais,
    com a taxa de inclusão de dependente do plano."""
    no_lugar = max(0, min(entram, exclusoes + saem - trocas))
    dentro = max(0, min(no_lugar, (maximo or 0) - trocas))
    return dentro, no_lugar - dentro


class PacienteConvenioContrato(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    plano_id = fields.Many2one(
        "gz.clinica.plano.comercial", string="Plano", readonly=True,
        index=True, ondelete="restrict",
        help="Congelado na adesão. Uma versão nova do plano vale para as "
             "próximas adesões, não para esta.")
    data_inicio_contrato = fields.Date(
        string="Início do contrato da família", readonly=True,
        help="Base da permanência mínima. Passa para o novo titular na "
             "transferência — a família não ganha fidelidade nova.")
    gz_permanencia_desde = fields.Date(
        string="Permanência própria desde", readonly=True, copy=False,
        help="S2/S10 (sabatina do dono, 06/12/2026): de quando conta a permanência PRÓPRIA deste "
             "dependente (a multa dele, quando entrou por termo com a cláusula). Vazio: a data da "
             "inclusão. Na mudança de titular, a pessoa leva a data; na troca no mesmo termo, quem "
             "entra fica com a de quem saiu; quem volta (readesão) começa do zero.")
    gz_permanencia_ate = fields.Date(
        string="Permanência até", compute="_compute_gz_permanencia_ate", help="Até quando a família tem permanência mínima. Sair antes gera a multa do plano.")
    evento_ids = fields.One2many(
        "gz.clinica.vinculo.evento", "vinculo_id", string="Histórico", help="Histórico imutável deste vínculo: adesão, inclusão, exclusão, troca, cancelamento, multa.")

    @api.depends("plano_id.permanencia_meses", "data_inicio_contrato")
    def _compute_gz_permanencia_ate(self):
        for v in self:
            meses = v.plano_id.permanencia_meses
            v.gz_permanencia_ate = (
                v.data_inicio_contrato + relativedelta(months=meses)
                if meses and v.data_inicio_contrato else False)

    # ------------------------------------------------------------------
    # Marcas de fluxo: só do servidor (F2-M1, FF3, 19/10/2026)
    # ------------------------------------------------------------------
    # `gz_transferencia` (o "caminho de gravação de sistema": pula o retroativo, a trava de pessoa,
    # convênio e titularidade, os eventos de entrada e saída, a multa e a readesão) e
    # `gz_cancelamento_registrado` (pula a multa, já registrada por `gz_cancelar_contrato`) vinham
    # do CONTEXTO — e o contexto de uma RPC é do cliente: a recepção desligava um titular por
    # `call_kw` com a marca e a família saía sem evento, sem multa e sem termo. A mesma correção do
    # E1-3 (FE2, `gz_contratos`): a marca só vale no caminho do servidor, `sudo` (`env.su` não vem
    # do cliente).
    # FF3c (19/10/2026, 1910b): só o `sudo` não bastava — um BOTÃO que eleva a `sudo` ("Cancelar
    # contrato", a remessa, a aprovação da solicitação do portal e a do autoatendimento) leva junto
    # o contexto de quem apertou, e a gravação chegava com `su` E com a marca forjada. Agora a marca
    # é a SENTINELA do servidor (`gz_marcas.MARCA`, um objeto que o JSON de uma RPC não produz): o
    # servidor marca com `with_context(gz_transferencia=MARCA)`, e `True` (ou qualquer valor que o
    # cliente mande) não vale em caminho nenhum. O `sudo` fica como defesa a mais (quem marca de
    # dentro grava em `sudo` depois de conferir quem pede: `gz_cancelar_contrato`,
    # `gz_transferir_titularidade`, a remessa, o autoatendimento). A limpeza da marca forjada na
    # entrada (FF3) saiu: o valor do cliente já não vale em nenhuma gravação, nem na cascata da
    # família, que corre em `sudo` com o contexto de quem chamou.
    def _gz_hoje_do_vinculo(self, convenio=None):
        """R1 (obra ARQ F3, E2; D8): o "hoje" da UNIDADE deste vínculo — a "Filial que atende" do
        `convenio` (padrão: o do vínculo; `_gz_empresa_da_regra`) ou, sem ela, a empresa ativa.
        Nunca o fuso do usuário (`fields.Date.context_today`): perto da meia-noite, a multa, os 7
        dias e a data da adesão mudavam de dia entre o backend e o balcão."""
        convenio = convenio if convenio is not None else self[:1].convenio_id
        return hoje_da_unidade(self.env, self._gz_empresa_da_regra(convenio))

    def _gz_marca(self, chave):
        """A marca de fluxo `chave` vale? Só a do servidor (a sentinela), no caminho do servidor
        (`sudo`)."""
        return bool(self.env.su and gz_marca(self.env, chave))

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        Plano = self.env["gz.clinica.plano.comercial"]
        Convenio = self.env["res.partner"]
        for vals in vals_list:
            # R1 (obra ARQ F3, E2): o "hoje" é o da UNIDADE do convênio, não o fuso do usuário
            convenio = Convenio.browse(vals.get("convenio_id") or [])
            vals.setdefault("data_adesao", self._gz_hoje_do_vinculo(convenio))
            self._gz_conferir_retroativo(vals.get("data_adesao"), convenio)
            if not vals.get("plano_id") and vals.get("convenio_id"):
                # Dependente entra no plano DA FAMÍLIA (auditoria
                # 22/09/2026): antes recebia o plano vigente na data da
                # inclusão, e uma família da versão 1 passava a ter as
                # trocas regidas pela versão 2 — o congelamento só valia
                # para o titular.
                plano = self._gz_plano_da_familia(
                    vals.get("titular_id"), vals["convenio_id"]) \
                    if vals.get("tipo_titularidade") == "dependente" \
                    else Plano.browse()
                if not plano:
                    plano = Plano.gz_vigente(
                        self.env["res.partner"].browse(vals["convenio_id"]),
                        vals["data_adesao"])
                vals["plano_id"] = plano.id or False
        registros = super().create(vals_list)
        if self._gz_marca("gz_transferencia"):
            return registros
        for v in registros:
            if v.tipo_titularidade == "titular":
                # C8/D5 (onda 2, O2D): o "Contrato novo" no backend de quem já teve contrato
                # encerrado neste convênio é READESÃO — o rótulo e a multa em aberto, pelo servidor
                readesao = v._gz_e_readesao()
                v.sudo().data_inicio_contrato = v.data_adesao
                v._gz_evento("adesao", valor=v.plano_id.taxa_adesao,
                             motivo=_("Readesão") if readesao else None)
                if readesao:
                    # D5 (dono, 24/11 19:09): não bloqueia — a multa anterior em aberto vai à
                    # fila "a conferir" do gestor
                    v._gz_registrar_multa_em_aberto()
                v._gz_cobrar_taxa(v.plano_id.taxa_adesao,
                                  _("Taxa de adesão"))
            elif v.ativo:
                v._gz_incluir_dependente()
        return registros

    def write(self, vals):
        if self._gz_marca("gz_transferencia"):
            return super().write(vals)
        # D6 (onda 1 do ciclo do contrato, 24/11/2026; C2/ODO-1): religar pela lista o TITULAR de
        # um contrato que já existiu é proibido. Reaproveitar a linha misturava dois contratos e
        # apagava a prova do anterior (o aceite). A readesão é "Contrato novo": linha nova, como o
        # balcão e o site fazem (`gz_clinica_adesao`, `_gz_cadastrar_titular`). Barra também a
        # aprovação da "Solicitação de convênio" do portal que religava a linha antiga. O caminho de
        # sistema (`gz_transferencia`, a sentinela) já saiu acima.
        if vals.get("ativo"):
            antigos = self.filtered(
                lambda v: not v.ativo and v.tipo_titularidade == "titular"
                and v._gz_tem_contrato_anterior())
            if antigos:
                raise UserError(_(
                    "%s já teve contrato neste convênio, encerrado, e o titular não é religado "
                    "pela lista. Para voltar, faça um 'Contrato novo' (é contrato novo: prazos e "
                    "permanência recomeçam).") % antigos[0].paciente_id.name)
        if "data_adesao" in vals:
            self._gz_conferir_retroativo(vals["data_adesao"])
        # A PESSOA e o CONVÊNIO de um vínculo com histórico não mudam
        # (auditoria 22/09/2026): trocar o paciente de um vínculo ativo
        # era uma troca de dependente sem regra nem registro, possível
        # pela API. Muda-se desativando este e criando outro.
        if {"paciente_id", "convenio_id"} & set(vals):
            for v in self.filtered("evento_ids"):
                if ("paciente_id" in vals and vals["paciente_id"]
                        != v.paciente_id.id) or ("convenio_id" in vals
                        and vals["convenio_id"] != v.convenio_id.id):
                    raise UserError(_(
                        "Não se troca a pessoa nem o convênio de um vínculo "
                        "com histórico. Desative este vínculo e crie outro "
                        "— assim a troca passa pelas regras do plano."))
        # TITULARIDADE não muda por edição (auditoria 22/09/2026): a
        # extensão de recepção transformava dependente em titular sem
        # evento nem início de contrato — uma saída da família por baixo
        # das regras. O caminho é "Transferir titularidade" (família
        # continua) ou desativar e criar outro vínculo (família nova).
        if "tipo_titularidade" in vals:
            for v in self.filtered("evento_ids"):
                if v.tipo_titularidade != vals["tipo_titularidade"]:
                    raise UserError(_(
                        "A titularidade de %s não muda por edição. Use "
                        "\"Transferir titularidade\" para passar a família "
                        "a outra pessoa, ou desative este vínculo e crie "
                        "outro para começar uma família nova."
                    ) % v.paciente_id.name)
        # Dependente que MUDA DE FAMÍLIA: sai de uma, entra na outra.
        mudando = {}
        if "titular_id" in vals:
            for v in self.filtered(
                    lambda x: x.ativo and x.tipo_titularidade == "dependente"
                    and x.titular_id.id != vals["titular_id"]):
                mudando[v.id] = v.titular_id
        entrando = saindo = self.browse()
        if "ativo" in vals:
            entrando = self.filtered(lambda v: not v.ativo) \
                if vals["ativo"] else self.browse()
            saindo = self.filtered("ativo") \
                if not vals["ativo"] else self.browse()
        # Saída do TITULAR por qualquer caminho — inclusive desligar
        # "Ativo" na lista — cobra a multa. A multa é calculada ANTES de
        # gravar: depois, a família já está inativa e a mensalidade que
        # serve de base vale zero.
        multas = {}
        if not self._gz_marca("gz_cancelamento_registrado"):
            for v in saindo.filtered(
                    lambda x: x.tipo_titularidade == "titular"):
                multas[v.id] = v.gz_calcular_multa()
        # S2 (sabatina do dono, 06/12): a saída do dependente com multa PRÓPRIA (S9: entrou por
        # termo com a cláusula) cobra a multa dele, à parte — a saída não é travada. Calculada
        # ANTES de gravar, como a do titular.
        multas_proprias = self._gz_multas_proprias_da_saida(saindo)
        resultado = super().write(vals)
        motivo = self.env.context.get("gz_motivo")
        # CLI-2 (pacote 0811p): a saída que a família NÃO escolheu (mudar de titular, sair para ter
        # o próprio contrato, sair a pedido próprio — Q49) não gasta troca. Marca do servidor (a
        # sentinela): `gz_sem_troca` do cliente não vale.
        sem_troca = gz_marca(self.env, "gz_sem_troca")
        for v in saindo:
            if v.tipo_titularidade == "dependente":
                # Integração da onda 2 (achado da O2F): o dependente que FALECEU sai sem gastar troca
                # — a família não escolheu trocar ninguém. O fato é do
                # servidor (o cadastro da pessoa), não do cliente.
                pessoa = v.paciente_id.sudo()
                faleceu = bool(pessoa.falecido or pessoa.data_falecimento
                               or pessoa.gz_falecimento_informado)
                v._gz_evento("exclusao", motivo=motivo, sem_troca=sem_troca or faleceu)
                if v.id in multas_proprias:
                    v._gz_registrar_multa_propria(multas_proprias[v.id])
                if not gz_marca(self.env, "gz_cascata_familia"):
                    # S3 (sabatina do dono, 06/12): as consultas marcadas de quem sai ficam "sem
                    # convênio" (particular) para a recepção — a mesma regra do cancelamento (D3);
                    # voltam ao convênio se a pessoa voltar (`vinculo_consultas_volta.py`)
                    v.gz_aplicar_escolhas_consultas(v._gz_consultas_da_saida(v))
            elif v.id in multas:
                v._gz_registrar_cancelamento(
                    v._gz_motivo_desistencia(motivo or _("Desativado no cadastro")),
                    multas[v.id])
        for v in entrando:
            if v.tipo_titularidade == "dependente":
                # Quem volta entra no plano ATUAL da família (após uma
                # readesão, o titular pode estar numa versão mais nova).
                plano = self._gz_plano_da_familia(v.titular_id.id,
                                                  v.convenio_id.id)
                if plano and plano != v.plano_id:
                    v.sudo().with_context(gz_transferencia=MARCA).write(
                        {"plano_id": plano.id})
                v._gz_incluir_dependente(reinclusao=True)
            else:
                v._gz_readesao()
        for v in self.filtered(lambda x: x.id in mudando):
            v._gz_evento("exclusao", titular=mudando[v.id],
                         motivo=_("Mudou para a família de %s") %
                         v.titular_id.name)
            plano = self._gz_plano_da_familia(v.titular_id.id,
                                              v.convenio_id.id)
            if plano and plano != v.plano_id:
                v.sudo().with_context(gz_transferencia=MARCA).write(
                    {"plano_id": plano.id})
            v._gz_incluir_dependente(reinclusao=True)
        return resultado

    def unlink(self):
        if self.filtered("evento_ids"):
            raise UserError(_(
                "Este vínculo tem histórico de contrato e não se apaga — "
                "desative-o. O histórico é o que prova trocas, "
                "cancelamentos e multas."))
        return super().unlink()

    # ------------------------------------------------------------------
    # Dependentes: incluir pagando é livre; trocar é limitado
    # ------------------------------------------------------------------
    def _gz_tem_contrato_anterior(self):
        """O vínculo já foi um contrato (D6)? Tem no histórico algum evento além do "aceite".

        O "aceite" sozinho é o termo de adesão assinado ANTES da aprovação, no vínculo que o
        pedido do site/balcão criou desligado e que nunca esteve ativo (`_gz_cadastrar_titular`,
        o mesmo critério de `_gz_passar_vinculo_do_pedido` no `gz_clinica_adesao`): ligá-lo é a
        adesão deste contrato, não a volta de um anterior. Qualquer outro evento ("adesao",
        "cancelamento", "multa", "transferencia", "aditivo", "reajuste"…) só existe num vínculo que
        já esteve ativo: religá-lo seria reaproveitar a linha de um contrato encerrado.

        Exceção: o pré-cadastro AGUARDANDO a aprovação cujo histórico é só "adesao" (e "aceite") —
        o vínculo de titular criado desligado SEM o caminho de sistema registra a adesão já na
        criação (`create`), e nunca saiu (sem "cancelamento", "transferencia"…). É o formato dos
        pré-cadastros que o teste `gz_clinica_adesao/tests/test_ff3c_aprovacao_marcas.py` monta.
        """
        self.ensure_one()
        eventos = self.sudo().evento_ids.filtered(lambda e: e.tipo != "aceite")
        if self.aguardando_aprovacao and not eventos.filtered(lambda e: e.tipo != "adesao"):
            return False
        return bool(eventos)

    def _gz_readesao(self):
        """Ligar o titular é ADESÃO na linha que nunca foi contrato (decidido em 23/09/2026).

        D6 (24/11/2026): a linha que JÁ foi contrato não chega aqui — o `write` recusa (o caminho é
        "Contrato novo", linha nova). Chegam a linha que o pedido do site/balcão criou desligada
        (`gz_adesao_nova`, na aprovação) e a linha sem histórico nenhum (legado sem eventos).

        Contrato novo: adesão e início do contrato hoje (permanência e
        prazos recomeçam), plano VIGENTE hoje e taxa de adesão. As trocas
        e a quarentena contam só dentro do contrato atual — então a
        família pode trazer de volta quem saiu no cancelamento.
        """
        self.ensure_one()
        # C8/D5 (onda 2, O2D): quem já teve contrato ENCERRADO neste convênio (outra linha, D6)
        # volta por READESÃO — o rótulo é do servidor, igual no site, no balcão e no backend
        readesao = self._gz_e_readesao()
        hoje = self._gz_hoje_do_vinculo()
        plano = self.env["gz.clinica.plano.comercial"].gz_vigente(
            self.convenio_id, hoje)
        self.sudo().with_context(gz_transferencia=MARCA).write({
            "data_adesao": hoje, "data_inicio_contrato": hoje,
            "plano_id": plano.id or self.plano_id.id,
        })
        # O cadastro do autoatendimento ativa o titular por aqui, na
        # aprovação (02/10/2026): é ADESÃO nova — salvo a pessoa que já teve contrato neste
        # convênio (C8: o site gravava "adesão" para a readesão). A marca é do servidor (FF3c):
        # `gz_adesao_nova` vindo do cliente não troca o rótulo do histórico.
        if readesao:
            motivo = _("Readesão")
        else:
            motivo = (_("Adesão pelo autoatendimento") if gz_marca(self.env, "gz_adesao_nova")
                      else _("Readesão"))
        self._gz_evento("adesao", motivo=motivo, valor=self.plano_id.taxa_adesao)
        self._gz_cobrar_taxa(self.plano_id.taxa_adesao, _("Taxa de adesão"))
        if readesao:
            # D5 (dono, 24/11 19:09): a readesão conclui; a multa anterior em aberto vai à fila
            # "a conferir" do gestor, sem efeito sobre o contrato novo
            self._gz_registrar_multa_em_aberto()

    @api.model
    def _gz_inicio_contrato_familia(self, titular_id, convenio_id):
        """Início do contrato ATUAL da família, como datetime (00:00).

        Trocas e quarentena contam só dele em diante: depois de uma
        readesão, o que aconteceu no contrato anterior não pesa.
        """
        vinc = self.sudo().search([
            ("paciente_id", "=", titular_id),
            ("convenio_id", "=", convenio_id),
            ("tipo_titularidade", "=", "titular"), ("ativo", "=", True),
        ], limit=1)
        if not vinc:
            return False
        # O MOMENTO da última adesão, não só o dia: cancelar e readerir no
        # mesmo dia deixaria as exclusões do cancelamento dentro da janela
        # nova — e a quarentena barraria quem a readesão traz de volta.
        adesao = self.env["gz.clinica.vinculo.evento"].sudo().search([
            ("vinculo_id", "=", vinc.id), ("tipo", "=", "adesao"),
        ], order="data desc, id desc", limit=1)
        if adesao:
            # Devolve o EVENTO: o horário tem precisão de segundos, e
            # cancelar e readerir no mesmo segundo empataria. A ordem de
            # registro (id) desempata sem ambiguidade.
            return adesao
        # Transferência de titularidade: o novo titular não tem adesão
        # própria — o contrato é o mesmo da família.
        inicio = vinc.data_inicio_contrato or vinc.data_adesao
        return fields.Datetime.to_datetime(inicio) if inicio else False

    @api.model
    def _gz_depois_do_inicio(self, inicio):
        """Filtro de domínio: eventos do contrato atual."""
        if not inicio:
            return []
        if isinstance(inicio, models.BaseModel):
            return [("id", ">", inicio.id)]
        return [("data", ">=", inicio)]

    def _gz_travar_familia(self, titular, convenio=None):
        """A trava por titular (até o fim da transação) que serializa quem CONTA a família antes de
        pôr alguém nela: a inclusão e o "Desfazer saída" (A10, 11/11/2026) — dois ao mesmo tempo
        passariam os dois pela contagem do limite do plano.

        ODO-4 (obra 2011, onda 1, tarefa D): o CANCELAMENTO (`gz_cancelar_contrato` e a cascata
        `_gz_desativar_dependentes`) e a ENTRADA de um dependente ativo (`_check_familia_integra`:
        a aprovação, a inclusão, o "Desfazer saída") pegam esta MESMA trava antes de ler a família.

        **Por que a trava sozinha não basta.** O Odoo roda em REPEATABLE READ: a fotografia do
        banco é tirada na PRIMEIRA consulta da transação (a sessão, o usuário), muito antes de
        chegar aqui. Quem espera a trava e a recebe depois do commit do outro continua lendo a
        fotografia velha — o cancelamento não via o dependente que a aprovação acabara de ligar, e
        a aprovação via o titular ainda ativo. Por isso a trava também GRAVA (sem mudar nada) a
        linha do titular: quem chega depois de um commit que gravou essa linha recebe do banco o
        erro de concorrência (`SerializationFailure`), e o Odoo repete a requisição inteira, já
        com a fotografia nova — o padrão das exceções do 20 (`vinculo_excecoes.py`, "ainda GRAVAM
        na linha do vínculo do titular"). `convenio`: só a linha do titular neste convênio."""
        if not titular:
            return
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (TRAVA_FAMILIA, titular.id))
        consulta = ("UPDATE gz_clinica_paciente_convenio SET write_date = write_date "
                    "WHERE paciente_id = %s AND tipo_titularidade = 'titular'")
        parametros = [titular.id]
        if convenio:
            consulta += " AND convenio_id = %s"
            parametros.append(convenio.id)
        self.env.cr.execute(consulta, parametros)

    def _gz_incluir_dependente(self, reinclusao=False):
        """Valida e registra a entrada de um dependente na família.

        Chamado DEPOIS de gravar: a recusa levanta, e o rollback desfaz a
        inclusão inteira. O prazo de uso do desconto conta desta data —
        quem entra por troca começa o próprio prazo.
        """
        self.ensure_one()
        plano = self.plano_id
        titular = self.titular_id
        agora = fields.Datetime.now()
        # REINCLUSÃO recomeça o prazo de uso do desconto: quem volta,
        # volta do zero. Na criação a data informada é respeitada —
        # cadastrar um associado antigo usa a adesão verdadeira dele.
        if reinclusao:
            # S5 (sabatina do dono, 06/12): quem volta começa do zero — o prazo de uso e a
            # permanência própria contam da volta
            self.sudo().with_context(gz_transferencia=MARCA).write({
                "data_adesao": self._gz_hoje_do_vinculo(), "gz_permanencia_desde": False})
        eh_troca = False
        dispensada = ""
        if plano and titular:
            # Duas inclusões simultâneas na mesma família passariam ambas
            # pela contagem de trocas: a checagem vive na transação, e
            # uma não enxerga a outra. A trava serializa por titular.
            self._gz_travar_familia(titular)
            if plano.dependentes_max:
                # A família pela primitiva única (T5; integrador da onda
                # 1, A10): a mesma contagem do portal e da mensalidade.
                ativos = len(self._gz_vinculos_familia(
                    titular, convenio=self.convenio_id))
                if ativos > plano.dependentes_max:
                    raise UserError(recusa("limite_dependentes", plano=plano.name,
                                           max=plano.dependentes_max, n=ativos)["texto"])
            devendo = self._gz_multa_de_dependente_em_aberto(titular, self.convenio_id)
            if devendo:
                raise UserError(recusa("cobranca_em_aberto", p=titular.name or "",
                                       v=_moeda_texto(devendo),
                                       quem=self._gz_quem_deve_multa_de_dependente(
                                           titular, self.convenio_id))["texto"])
            inicio_contrato = self._gz_inicio_contrato_familia(
                titular.id, self.convenio_id.id)
            do_contrato = self._gz_depois_do_inicio(inicio_contrato)
            # C13 (onda 2, O2D): a quarentena pelo PONTO ÚNICO da regra (`_gz_quarentena`), o
            # mesmo que a prévia (`gz_previa_entrada`) confere antes de a família assinar
            quarentena = self._gz_quarentena(plano, titular, self.paciente_id, self.convenio_id,
                                             do_contrato, agora)
            # a quarentena dispensada pelo administrador (exceção, com motivo no evento)
            dispensada = self._gz_quarentena_dispensada() if quarentena else ""
            if quarentena and not dispensada:
                raise UserError(quarentena["texto"])
            exclusoes, trocas = self._gz_trocas_no_periodo(
                plano, titular, self.convenio_id, do_contrato, agora)
            # R3: a fórmula única (a da prévia); S1: sem troca no plano, entra a mais (com a taxa)
            novas, a_mais = regra_troca(exclusoes, trocas, 0, 1, plano.trocas_max)
            eh_troca = bool(novas)
            if a_mais and not dispensada:
                dispensada = frase_troca_sem_vaga(trocas, plano.trocas_max or 0,
                                                  plano.trocas_periodo_meses,
                                                  plano.taxa_inclusao_dependente)
        self._gz_evento("inclusao", eh_troca=eh_troca,
                        valor=plano.taxa_inclusao_dependente,
                        motivo=dispensada or None)
        self._gz_cobrar_taxa(plano.taxa_inclusao_dependente,
                             _("Taxa de inclusão de dependente"))

    def _gz_quarentena_da_volta(self, plano, titular, do_contrato, agora):
        """(saída no fuso da unidade, dia da volta) ou None — a janela S4 (O2F). Integração da
        onda 2: delega ao PONTO ÚNICO da regra (`_gz_quarentena`, O2D), que já conta a família
        pela linhagem (O2B)."""
        self.ensure_one()
        quarentena = self._gz_quarentena(plano, titular, self.paciente_id, self.convenio_id,
                                         do_contrato, agora)
        if not quarentena:
            return None
        fuso = (self.convenio_id.convenio_company_id or self.env.company)._gz_fuso()
        return pytz.UTC.localize(quarentena["saiu"].data).astimezone(fuso), quarentena["volta"]

    @api.model
    def _gz_quarentena(self, plano, titular, pessoa, convenio, do_contrato, agora):
        """A QUARENTENA de reinclusão — o PONTO ÚNICO da regra (C13, onda 2, O2D): a inclusão
        (`_gz_incluir_dependente`, na aprovação) e a prévia (`gz_previa_entrada`, antes de a
        família assinar) leem daqui.

        `pessoa` saiu desta família (do `titular`), no contrato atual (`do_contrato`), há menos
        dias que a quarentena do plano? Devolve {"saiu": evento, "volta": date, "texto": recusa}
        ou {} (sem quarentena). A dispensa do administrador (`_gz_quarentena_dispensada`) é de quem
        chama: só a inclusão a conhece."""
        if not (plano and plano.quarentena_reinclusao_dias and titular and pessoa):
            return {}
        limite = agora - relativedelta(days=plano.quarentena_reinclusao_dias)
        # a saída desfeita (engano) não conta (`vinculo_excecoes.py`)
        # BUG-05 (O2B): a família pela LINHAGEM — a transferência não zera a quarentena
        saiu = self.env["gz.clinica.vinculo.evento"].sudo().search(Domain.AND([
            self._gz_dominio_eventos_familia(titular, convenio), [
            ("paciente_id", "=", pessoa.id),
            ("tipo", "=", "exclusao"), ("anulacao_ids", "=", False),
            ("data", ">=", limite)], do_contrato or []]), order="data desc", limit=1)
        if not saiu:
            return {}
        # A10 (11/11/2026): as datas no dia da UNIDADE — a saída às 22h30 de Brasília (01h30 UTC)
        # aparecia com o dia seguinte
        fuso = (convenio.convenio_company_id or self.env.company)._gz_fuso()
        saiu_local = pytz.UTC.localize(saiu.data).astimezone(fuso)
        volta = (saiu_local + relativedelta(days=plano.quarentena_reinclusao_dias)).date()
        # conselho V3, OPS-6: a recepção sabe que é regra (não defeito) e a quem levar a exceção
        texto = _(
            "%(p)s saiu desta família em %(saida)s e só pode "
            "voltar a partir de %(volta)s.\n\nA regra do "
            "plano impede (a quarentena evita o revezamento de "
            "pessoas no mesmo benefício). Só o administrador "
            "pode abrir exceção (com motivo); se "
            "a saída foi engano, o gestor pode desfazê-la "
            "(\"Exceções\" no contrato)."
        ) % {"p": pessoa.name, "saida": saiu_local.strftime("%d/%m/%Y"),
             "volta": volta.strftime("%d/%m/%Y")}
        return {"saiu": saiu, "volta": volta, "texto": texto}

    @api.model
    def _gz_trocas_no_periodo(self, plano, titular, convenio, do_contrato, agora):
        """(exclusões, trocas) da família no período de trocas do plano — a MESMA conta da
        inclusão (`_gz_incluir_dependente`) e da prévia (`gz_previa_entrada`)."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        desde = agora - relativedelta(months=plano.trocas_periodo_meses)
        # BUG-05 (O2B): a família pela LINHAGEM (`_gz_dominio_eventos_familia`) — os eventos de
        # cada titular desde que recebeu a família até a entregar; a transferência não zera trocas
        # O5B (D1, troca de cooperativa): o convênio pela LINHAGEM também — a família que mudou de
        # cooperativa traz as trocas do convênio anterior (`_gz_dominio_convenio_familia`)
        dominio = Domain.AND([self._gz_dominio_eventos_familia(titular, convenio),
                              self._gz_dominio_convenio_familia(titular, convenio),
                              [("data", ">=", desde)], do_contrato])
        # a saída desfeita (engano) não conta como troca (`vinculo_excecoes.py`)
        # nem a saída que a família não escolheu (CLI-2, `gz_sem_troca`)
        return (Evento.search_count(dominio & Domain([("tipo", "=", "exclusao"),
                                                      ("anulacao_ids", "=", False),
                                                      ("gz_sem_troca", "=", False)])),
                Evento.search_count(dominio & Domain([("tipo", "=", "inclusao"),
                                                      ("eh_troca", "=", True)])))

    @api.model
    def _gz_dominio_convenio_familia(self, titular, convenio):
        """Os eventos de que CONVÊNIO contam para a família de `titular` em `convenio` (as trocas).
        Aqui, só o próprio; a troca de cooperativa (O5B, `vinculo_troca_convenio.py`) acrescenta o
        convênio anterior até o momento da troca."""
        return Domain("convenio_id", "=", convenio.id)

    @api.private
    def gz_quarentena_na_familia(self, pessoa):
        """C13 (onda 2, O2D): a QUARENTENA de `pessoa` para entrar na família DESTE titular,
        ANTES de a família assinar — a mesma conta da aprovação (`_gz_quarentena`, chamada também
        por `_gz_incluir_dependente`). Devolve o texto da recusa, ou "".

        O titular que ainda não está ativo (o pré-cadastro, a readesão) começa o contrato na
        aprovação: as saídas do contrato anterior não contam (`_gz_inicio_contrato_familia`) —
        nada a recusar."""
        self.ensure_one()
        vinculo = self.sudo()
        plano = vinculo.plano_id
        if not (plano and pessoa and vinculo.ativo and vinculo.tipo_titularidade == "titular"):
            return ""
        titular = vinculo.paciente_id
        do_contrato = self._gz_depois_do_inicio(
            self._gz_inicio_contrato_familia(titular.id, vinculo.convenio_id.id))
        quarentena = self._gz_quarentena(plano, titular, pessoa.sudo(), vinculo.convenio_id,
                                         do_contrato, fields.Datetime.now())
        return quarentena.get("texto", "")

    @api.private
    def gz_previa_entrada(self, saem=0, entram=0, pessoas=None):
        """FR15 (26/10/2026): a PRÉVIA, sem gravar, de "saem N e entram M" na família DESTE
        titular — o limite de dependentes e o de trocas do plano, pela mesma conta da inclusão.
        Antes, a regra só rodava na aprovação, quando quem saía JÁ tinha saído: com as trocas
        esgotadas, A saía e B era recusado (sem volta).

        C13 (onda 2, O2D): `pessoas` (res.partner) — quem ENTRA e já tem cadastro (achado pelo
        CPF). A quarentena de cada uma é conferida pelo ponto único da regra (`_gz_quarentena`),
        a mesma conta da aprovação: a família não assina um termo que a aprovação recusaria.
        Quem não tem cadastro (o menor sem CPF, a pessoa nova) não tem saída a contar.

        Devolve {"erro": texto ou "", "trocas": quantas entradas contam como troca} e, desde a
        onda 3 (T1-A, porte do 20; as duas chaves acima não mudam), "ficariam" (dependentes ativos
        depois da mudança), "trocas_usadas" (as do período, quando há entrada a contar),
        "trocas_max" e "dependentes_max" do plano (0 = sem plano ou sem limite)."""
        self.ensure_one()
        plano = self.sudo().plano_id
        titular = self.paciente_id
        ativos = len(self.sudo()._gz_vinculos_familia(titular, convenio=self.convenio_id)) \
            if self.tipo_titularidade == "titular" else 0
        base = {"ficariam": ativos - saem + entram, "trocas_usadas": 0,
                "trocas_max": plano.trocas_max or 0, "dependentes_max": plano.dependentes_max or 0}
        if not plano or not entram or self.tipo_titularidade != "titular":
            return dict(base, erro="", codigo="", trocas=0, a_mais=0)
        agora = fields.Datetime.now()
        if plano.dependentes_max:
            if ativos - saem + entram > plano.dependentes_max:
                return dict(base, erro=recusa("limite_dependentes", plano=plano.name,
                                              max=plano.dependentes_max,
                                              n=ativos - saem + entram)["texto"],
                            codigo="limite_dependentes", trocas=0, a_mais=0)
        devendo = self._gz_multa_de_dependente_em_aberto(titular, self.convenio_id)
        if devendo:     # S2g: a multa de dependente em aberto trava a inclusão
            return dict(base, erro=recusa("cobranca_em_aberto", p=titular.name or "",
                                          v=_moeda_texto(devendo),
                                          quem=self._gz_quem_deve_multa_de_dependente(
                                              titular, self.convenio_id))["texto"],
                        codigo="cobranca_em_aberto", trocas=0, a_mais=0)
        do_contrato = self._gz_depois_do_inicio(
            self._gz_inicio_contrato_familia(titular.id, self.convenio_id.id))
        for pessoa in (pessoas or self.env["res.partner"]).sudo():
            quarentena = self.gz_quarentena_na_familia(pessoa)
            if quarentena:
                return dict(base, erro=quarentena, codigo="quarentena", trocas=0, a_mais=0)
        exclusoes, trocas = self._gz_trocas_no_periodo(plano, titular, self.convenio_id,
                                                       do_contrato, agora)
        base["trocas_usadas"] = trocas
        # R3: a fórmula única (`regra_troca`); S1: a entrada "no lugar" de alguém sem troca no
        # plano não é recusada — entra a mais, com a taxa de inclusão (`a_mais`)
        novas, a_mais = regra_troca(exclusoes, trocas, saem, entram, plano.trocas_max)
        return dict(base, erro="", codigo="", trocas=novas, a_mais=a_mais)

    # ------------------------------------------------------------------
    # Prazo para uso do desconto
    # ------------------------------------------------------------------
    def gz_desconto_liberado_em(self, procedimento):
        """Data a partir da qual ESTA pessoa tem o desconto, ou False."""
        self.ensure_one()
        if not (self.plano_id and self.data_adesao and procedimento):
            return False
        dias = self.plano_id.gz_dias_prazo(procedimento)
        return self.data_adesao + relativedelta(days=dias) if dias \
            else False

    # ------------------------------------------------------------------
    # Permanência e cancelamento
    # ------------------------------------------------------------------
    def _gz_assinatura_da_adesao(self):
        """Quando o termo de adesão DESTE contrato foi assinado (UTC, sem fuso), ou False.

        Ponto de contribuição (o padrão do 20): o módulo que guarda o termo assinado responde
        (`gz_portal_recepcao`, pelo `gz.contrato`); sem ele, os 7 dias contam só da adesão."""
        self.ensure_one()
        return False

    def _gz_janela_desistencia(self, dia):
        """A janela da desistência em 7 dias (CDC art. 49) — o PONTO ÚNICO da regra no backend.

        CLI-5 / FIX-14 (pacote 0811p; dono, Q7 de 12/11 07:51: "vale em todo caminho do
        backend"): conta do dia seguinte à assinatura do termo de adesão (no fuso da unidade) ou da
        adesão, o que for mais tarde — a regra mais favorável ao associado, a mesma da Gestão de
        Contratos (`gz.recepcao.desistencia._gz_prazo`). {"prazo": date|False, "dentro": bool}."""
        self.ensure_one()
        vinculo = self.sudo()
        bases = []
        assinatura_em = vinculo._gz_assinatura_da_adesao()
        if assinatura_em:
            fuso = (vinculo.convenio_id.convenio_company_id or self.env.company)._gz_fuso()
            bases.append(pytz.UTC.localize(assinatura_em).astimezone(fuso).date())
        if vinculo.data_adesao:
            bases.append(vinculo.data_adesao)
        prazo = (max(bases) + relativedelta(days=DIAS_DESISTENCIA)) if bases else False
        dia = fields.Date.to_date(dia) if dia else False
        return {"prazo": prazo, "dentro": bool(prazo and dia and dia <= prazo)}

    def _gz_motivo_desistencia(self, motivo, dia=None):
        """O motivo do cancelamento, com "desistência em 7 dias" quando a saída cai na janela (o
        histórico diz por que não houve multa)."""
        self.ensure_one()
        if self._gz_janela_desistencia(dia or self._gz_hoje_do_vinculo())["dentro"]:
            return _("%s — desistência em até 7 dias da adesão: sem multa (CDC art. 49)") % motivo
        return motivo

    # API em Python (assistentes, remessa, ponte dos termos), não RPC (INTA4): era o
    # `@api.private` do `aceite_contrato.py`, que agora estende `_gz_multa_da_familia`
    @api.private
    def gz_calcular_multa(self, data=None):
        """(valor, meses_restantes) da saída antecipada da família.

        Dentro dos 7 dias da desistência não há multa, por QUALQUER caminho (CLI-5): desligar o
        titular na lista, "Cancelar contrato", a remessa, a prévia do assistente e a Gestão de
        Contratos passam todos por aqui. S6 (sabatina do dono, 06/12): no titular, a multa é a SOMA
        POR PESSOA (`gz_multa_por_pessoa`) — igual à de antes enquanto nenhum dependente entrou
        com a cláusula de multa própria (S9)."""
        self.ensure_one()
        valor, restantes, _pessoas = self._gz_multa_da_familia(data)
        return valor, restantes

    @api.private
    def gz_multa_por_pessoa(self, data=None):
        """S6: a multa do cancelamento, pessoa a pessoa — [{"vinculo_id", "nome", "papel",
        "valor", "meses", "porque"}] (`porque`: o código de `familia_frases.PORQUES_SEM_MULTA`
        quando o valor é zero)."""
        self.ensure_one()
        return self._gz_multa_da_familia(data)[2]

    def _gz_multa_da_familia(self, data=None):
        """(valor, meses, pessoas): a regra ÚNICA da multa da família (R4). O dependente com a
        cláusula (S9) entra com a multa PRÓPRIA (`_gz_multa_propria`: a permanência e os 7 dias
        dele, S2/S7); os outros, com a mensalidade dele × os meses que faltam à família, como
        sempre. O modelo "fixa" é da família (uma multa só)."""
        self.ensure_one()
        plano = self.plano_id
        data = fields.Date.to_date(data) or self._gz_hoje_do_vinculo()  # R1: o dia da unidade
        restantes, porque = 0, ""
        if self._gz_janela_desistencia(data)["dentro"]:
            porque = "desistencia"
        elif not (plano and plano.permanencia_meses and plano.multa_modelo != "nenhuma"):
            porque = "sem_multa_no_plano"
        elif not (self.gz_permanencia_ate and data < self.gz_permanencia_ate):
            porque = "cumprida"
        else:
            delta = relativedelta(self.gz_permanencia_ate, data)
            # S4: mês começado conta inteiro
            restantes = delta.years * 12 + delta.months + (1 if delta.days else 0)
        if plano.multa_modelo == "fixa":
            return (plano.multa_valor_fixo or 0.0) if restantes else 0.0, restantes, []
        percentual = (plano.multa_percentual or 0.0) / 100.0
        familia = self.gz_mensalidade_da_familia(self.paciente_id, self.convenio_id)
        if self.tipo_titularidade != "titular":
            # o vínculo de dependente com permanência própria (o ex-titular, Q60): a conta de sempre
            return round(familia["total"] * restantes * percentual, 2), restantes, []
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        pessoas, comum = [], 0.0
        for item in familia["pessoas"]:
            vinculo = Vinc.browse(item["vinculo_id"])
            if item["titularidade"] == "dependente" \
                    and vinculo._gz_tem_clausula_multa_dependente():
                pessoas.append(vinculo._gz_multa_propria(data))
                continue
            comum += item["valor"] or 0.0
            pessoas.append({"vinculo_id": vinculo.id, "nome": item["nome"] or "",
                            "papel": item["titularidade"], "meses": restantes,
                            "valor": round((item["valor"] or 0.0) * restantes * percentual, 2),
                            "porque": "" if restantes else porque})
        valor = round(comum * restantes * percentual, 2) + sum(
            p["valor"] for p in pessoas if p.get("propria"))
        return round(valor, 2), restantes, pessoas

    #: BUG-3 (C2): as marcas de contexto da saída que NÃO cobram a multa própria → o porquê
    EXCECOES_DA_MULTA_PROPRIA = (
        ("gz_troca_no_termo", "troca"),             # S2d: a troca no mesmo termo
        ("gz_sem_troca", "nao_escolheu"),          # S2c/S10: a pedido próprio, mudar de titular
        ("gz_cascata_familia", "cascata"),          # S6: está na soma do cancelamento
        ("gz_cancelamento_registrado", "cascata"),
        (MARCA_ISENCAO, "isencao"),                 # S8: a isenção conferida pelo servidor
    )

    @api.private
    def _gz_multa_propria_na_saida(self, dia=None, excecao=""):
        """BUG-3 (revisão da F3, C2): A REGRA ÚNICA da multa própria deste dependente quando ele
        SAI — a prévia do motor, a prévia da alteração ("Editar contrato") e o efeito (o `write`)
        chamam esta. É `_gz_multa_propria` (S2/S4/S7/S9) com as exceções: a saída que a família não
        escolheu, a troca no mesmo termo (S2d), quem cai junto no cancelamento (S6), a isenção
        (S8: a do gestor, `excecao="isencao"`, ou a marca do servidor), o falecimento e a janela
        sem multa de um reajuste. `excecao`: o porquê que quem chama já sabe (a prévia: "troca",
        "isencao"); vazio = lido das marcas da gravação. Devolve o item de `_gz_multa_propria`
        (valor zero e o `porque` da exceção, quando há)."""
        self.ensure_one()
        v = self.sudo()
        dia = fields.Date.to_date(dia) or v._gz_hoje_do_vinculo()
        item = v._gz_multa_propria(dia)
        if not item["valor"]:
            return item
        porque = excecao or next((codigo for marca, codigo in self.EXCECOES_DA_MULTA_PROPRIA
                                  if gz_marca(self.env, marca)), "")
        pessoa = v.paciente_id
        if not porque and (pessoa.falecido or pessoa.data_falecimento
                           or pessoa.gz_falecimento_informado):
            porque = "falecimento"
        if not porque and self.env["gz.clinica.reajuste"].sudo().gz_janela_sem_multa(
                v.convenio_id, dia):
            porque = "reajuste"
        if porque:
            return dict(item, valor=0.0, meses=0, porque=porque)
        return item

    def _gz_multas_proprias_da_saida(self, saindo):
        """S2: {vínculo: multa própria} dos dependentes que SAEM nesta gravação e pagam a multa
        deles — pela regra única `_gz_multa_propria_na_saida` (BUG-3, C2)."""
        multas = {}
        # Decisão 6 (F3 etapa 3c): o termo de saída assinado cobra a multa do dia do PEDIDO (o
        # motor põe o dia com a marca do servidor; o `gz_multa_dia` do cliente não vale)
        dia = self.env.context.get("gz_multa_dia") if gz_marca(
            self.env, MARCA_DIA_DO_PEDIDO) else None
        for v in saindo.filtered(lambda x: x.tipo_titularidade == "dependente").sudo():
            propria = v.with_env(self.env)._gz_multa_propria_na_saida(dia)
            if propria["valor"]:
                multas[v.id] = propria
        return multas

    @api.private
    def _gz_dia_do_pedido_da_saida(self, pedido_em):
        """Decisão 6 do dono (15/12, F3 etapa 3c): o DIA DO PEDIDO da saída — a hora em que o
        termo de saída foi gerado (`pedido_em`, UTC), no dia da UNIDADE deste vínculo. É o dia da
        multa de quem sai: a que o termo imprime é a que o efeito cobra, assinado quando for
        (como o cancelamento, `gz_rc_saida_pedido_em`). Sem `pedido_em`: None (vale o dia de
        quem chama)."""
        if not pedido_em:
            return None
        return hoje_da_unidade(self.env, self[:1]._gz_empresa_da_regra(),
                               fields.Datetime.to_datetime(pedido_em))

    def _gz_registrar_multa_propria(self, multa):
        """S2/S2f: a multa própria do dependente vira cobrança À PARTE — a fatura no TITULAR (a
        regra única `_gz_faturar`: a unidade que presta, em rascunho para a recepção conferir) e o
        evento "multa" no vínculo dele. O meio (Pix/boleto na hora) é da cobrança da unidade."""
        self.ensure_one()
        texto = "%s mês(es) restante(s) da permanência própria de %s" % (
            multa["meses"], multa["nome"])
        fatura = self._gz_faturar(multa["valor"], _("Multa por saída antecipada de dependente — "
                                                    "%s mês(es) restante(s)") % multa["meses"])
        return self._gz_evento("multa", valor=multa["valor"], fatura=fatura, motivo=texto)

    @api.model
    def _gz_pares_da_troca(self, saem, entram, dia=None):
        """REAUD-2 (obra ARQ F3, C3; decisão do dono de 15/12): A REGRA ÚNICA da troca no MESMO
        pedido (S2d/S2e) — quem SAI em par com quem ENTRA. Cada entrada isenta UMA saída: a de
        maior multa própria (`_gz_multa_propria_na_saida`; empate: o vínculo mais antigo). Quem
        sai a mais paga a multa dele ("saída sozinha cobra", RETOMADA_0712). `entram`: quantos
        entram. Devolve os vínculos de `saem` em par, NA ORDEM dos pares (o 1º par é o da maior
        multa) — a prévia da alteração, a do motor, a marca do termo e a herança leem esta."""
        saem = saem.sudo()
        quantos = max(int(entram or 0), 0)
        if not (quantos and saem):
            return saem.browse()
        valor = {v.id: v._gz_multa_propria_na_saida(dia)["valor"] for v in saem}
        return saem.sorted(lambda v: (-valor[v.id], v.id))[:quantos]

    @api.private
    def _gz_cobrar_multa_da_troca_desfeita(self, porque):
        """REAUD-2 (C3; decisão do dono de 15/12): a entrada da troca no mesmo pedido NÃO se
        concretizou (o pedido recusado ou encerrado, ou aprovado com menos gente que os pares) —
        quem saiu em par (`self`) perde a isenção: a multa própria é cobrada agora, à parte
        (`_gz_registrar_multa_propria`), calculada no dia da SAÍDA pela regra única
        (`_gz_multa_propria_na_saida`). Quem já voltou (saída desfeita), teve outro fato depois da
        saída ou já tem a multa desta saída não é cobrado. `porque`: vai à nota da ficha. Devolve
        os eventos "multa" lançados."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        lancados = Evento.browse()
        for v in self.sudo().filtered(lambda x: x.tipo_titularidade == "dependente"
                                      and not x.ativo):
            saida = v._gz_ultima_saida()
            if not saida or v._gz_multas_da_saida(saida):
                continue
            dia = hoje_da_unidade(self.env, v._gz_empresa_da_regra(), saida.data)
            multa = v._gz_multa_propria_na_saida(dia)
            if not multa["valor"]:
                continue
            evento = v._gz_registrar_multa_propria(multa)
            lancados |= evento
            v.paciente_id.with_context(gz_registro_clinico=True).message_post(
                body=Markup("<p>%s</p>") % (_(
                    "A troca no mesmo pedido não se concretizou (%(p)s): a multa própria da saída "
                    "de %(n)s (%(v)s) foi lançada.") % {
                    "p": porque, "n": v.paciente_id.name or "",
                    "v": _moeda_texto(multa["valor"])}),
                subtype_xmlid="mail.mt_note")
        return lancados

    @api.private
    def _gz_herdar_permanencia_da_troca(self, saiu):
        """S2e (sabatina do dono, 06/12; E5 da obra ARQ F3): na troca no MESMO termo (sai um, entra
        outro), quem ENTRA (`self`, os vínculos novos) fica com o tempo que faltava a quem SAIU
        em par (`saiu`, NA ORDEM dos pares de `_gz_pares_da_troca` — REAUD-2, C3): a permanência
        própria dele passa a contar de onde a de quem saiu contava (`gz_permanencia_desde`, ou a
        inclusão). O 1º que entra fica com o 1º par; quem entra a mais começa do zero. Devolve os
        vínculos que herdaram."""
        herdaram = self.browse()
        for entra, sai in zip(self.sudo().sorted("id"), saiu.sudo()):
            desde = sai.gz_permanencia_desde or sai.data_adesao
            if desde and desde != entra.data_adesao:
                entra.with_context(gz_transferencia=MARCA).write({"gz_permanencia_desde": desde})
                herdaram |= entra
        return herdaram

    @gz_despacho
    def _gz_tem_clausula_multa_dependente(self):
        """S9 (sabatina do dono, 06/12): este dependente entrou por um termo cuja versão tem a
        cláusula da multa própria? Só ele tem multa própria (S2); quem já estava dentro, não. O
        módulo dos termos responde (`gz_contratos_clinica`); sem ele, ninguém tem."""
        return False

    @api.private
    def _gz_multa_propria(self, data=None):
        """S2/S4/S7/S9: a multa PRÓPRIA deste dependente — {"vinculo_id", "nome", "papel", "valor",
        "meses", "porque", "propria": True, "ate"}. A permanência conta da entrada dele
        (`gz_permanencia_desde`, ou a inclusão); tirar antes = a mensalidade dele × os meses que
        faltam (mês começado conta inteiro, S4); nos 7 dias da entrada dele, sem multa (S7). Sem a
        cláusula (S9), zero."""
        self.ensure_one()
        v = self.sudo()
        data = fields.Date.to_date(data) or v._gz_hoje_do_vinculo()
        item = {"vinculo_id": v.id, "nome": v.paciente_id.name or "", "papel": "dependente",
                "valor": 0.0, "meses": 0, "porque": "", "propria": True, "ate": False}
        if not v._gz_tem_clausula_multa_dependente():
            return dict(item, porque="sem_clausula")
        plano = v._gz_plano_da_familia(v.titular_id.id, v.convenio_id.id) or v.plano_id
        desde = v.gz_permanencia_desde or v.data_adesao
        if not (plano and plano.permanencia_meses and plano.multa_modelo == "proporcional"
                and desde):
            return dict(item, porque="sem_multa_no_plano")
        prazo = desde + relativedelta(days=DIAS_DESISTENCIA)
        if data <= prazo:
            return dict(item, porque="desistencia", ate=prazo)
        ate = desde + relativedelta(months=plano.permanencia_meses)
        if data >= ate:
            return dict(item, porque="cumprida")
        delta = relativedelta(ate, data)
        meses = delta.years * 12 + delta.months + (1 if delta.days else 0)
        valor = (v.convenio_id.valor_dependente or 0.0) * meses \
            * (plano.multa_percentual or 0.0) / 100.0
        return dict(item, valor=round(valor, 2), meses=meses, ate=ate)

    # API em Python (assistentes, remessa, ponte dos termos), não RPC: recebe registro e grava em
    # `sudo`; o papel é conferido, mas não a família/unidade dos ids — `@api.private` (INTA4,
    # 16/10/2026, item A.5: pública quando a ponte `gz_contratos_clinica` não está instalada).
    @api.private
    def gz_cancelar_contrato(self, motivo, data=None, isentar_multa=False):
        """Encerra o contrato da família, cobrando a multa se houver.

        `isentar_multa`: saída sem multa (ex.: discordância de um reajuste
        dentro da janela, falecimento). Fica registrado no motivo. Isentar é do
        GESTOR (C4, D7 do dono), salvo as isenções que o próprio servidor confere
        (`_gz_conferir_isencao`).

        ODO-4: pega a trava da família ANTES de ler a família (a multa lê a
        mensalidade; a cascata, os dependentes) — a mesma da inclusão e da
        aprovação (`_gz_travar_familia`)."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_cancelar_contrato")
        self.ensure_one()
        # F2-M1 (FF3): a marca `gz_cancelamento_registrado` só vale em `sudo` — a gravação passa a
        # ser do servidor, DEPOIS de conferir o papel (acima) e o acesso a este vínculo (o que a
        # gravação como o usuário conferia). Sem o `sudo`, a marca não valeria e a multa seria
        # calculada e registrada duas vezes. FF3c: a marca é a sentinela do servidor (`MARCA`) — as
        # marcas que o cliente mande junto com o botão não valem nesta gravação nem na cascata.
        self.check_access("write")
        if self.tipo_titularidade != "titular":
            raise UserError(_("O contrato se cancela pelo titular."))
        # ODO-4: a trava ANTES de ler (a família, a multa e o próprio "ativo"): a aprovação de um
        # dependente ao mesmo tempo espera, ou é repetida pelo Odoo com a família como ficou
        self._gz_travar_familia(self.paciente_id, self.convenio_id)
        # FR14 (26/10/2026, dono: "só não gere multas duplas"): o contrato JÁ cancelado não se
        # cancela de novo. Antes, o segundo cancelamento (o gestor no Odoo depois da recepção, o
        # assistente aberto duas vezes) calculava e faturava a multa outra vez — a multa fixa saía
        # em dobro (a percentual dava zero só por acaso: a família inativa não tem mensalidade).
        if not self.ativo:
            raise UserError(_("O contrato de %s já está cancelado. Nada foi cobrado de novo.")
                            % self.paciente_id.name)
        self._gz_conferir_isencao(data, isentar_multa)
        multa = (0.0, 0) if isentar_multa else self.gz_calcular_multa(data)
        if not isentar_multa:
            motivo = self._gz_motivo_desistencia(motivo, data)
        self._gz_registrar_cancelamento(motivo, multa)
        self.sudo().with_context(gz_cancelamento_registrado=MARCA,
                                 gz_motivo=motivo).write({"ativo": False})
        return multa[0]

    @api.private
    def _gz_pode_isentar(self):
        """Quem isenta a multa por decisão própria: o gestor da clínica ou o administrador do
        sistema. `env.su` NÃO conta: a Gestão de Contratos (o balcão) chama em `sudo` com o usuário
        da recepção. REAUD-5 (C3): a regra é a do motor de família (`_gz_pode_isentar_multa`, pelos
        papéis do usuário, `_gz_ator_papeis`) — um dono só para o cancelamento, a adesão e o
        "Tirar do contrato"."""
        from .familia_ator import Ator
        return self.env["gz.clinica.familia"]._gz_pode_isentar_multa(Ator.interno(self.env.user))

    @api.private
    def _gz_conferir_isencao(self, data, isentar_multa):
        """C4 (SEG-3 e o SEG-2 do backend; D7 do dono: "isenção de multa só o gestor").

        Antes, `gz_cancelar_contrato(isentar_multa=True)` só pedia o papel recepção, e o assistente
        "Cancelar contrato" deixava a recepção marcar "sem multa" (e escolher a data): a regra
        "multa só pelo gestor" valia no balcão (V4) e não valia na tela ao lado.

        Passa sem o gestor só o que o SERVIDOR confere:
        (a) a janela de saída sem multa de um reajuste (`gz.clinica.reajuste.gz_janela_sem_multa`);
        (b) os 7 dias da desistência (`_gz_janela_desistencia`, o ponto único da regra);
        (c) o caminho do sistema que já conferiu (`MARCA_ISENCAO`, a sentinela, em `sudo`).
        As janelas (a) e (b) valem na data de HOJE, ou na data informada se for depois: a data
        para trás é declarada por quem cancela, e é ela que decidiria a isenção (SEG-2). Pelo mesmo
        motivo, a data anterior a hoje que tira (ou baixa) a multa também é do gestor, mesmo sem
        marcar "sem multa"."""
        self.ensure_one()
        if self._gz_pode_isentar() or self._gz_marca(MARCA_ISENCAO):
            return
        hoje = hoje_da_unidade(self.env)    # ARQ-1: o "hoje" da unidade, não o fuso do usuário
        dia = fields.Date.to_date(data) if data else hoje
        if isentar_multa:
            base = max(dia, hoje)
            if self.env["gz.clinica.reajuste"].sudo().gz_janela_sem_multa(
                    self.convenio_id, base) or self._gz_janela_desistencia(base)["dentro"]:
                return
            raise AccessError(_(
                "Isentar a multa é do gestor. Sem multa, pela recepção, só na janela de um "
                "reajuste ou nos 7 dias da desistência contados até hoje. Cancele com a multa do "
                "plano ou peça ao gestor da unidade."))
        if dia < hoje:
            na_data, _meses = self.gz_calcular_multa(dia)
            hoje_valor, _meses = self.gz_calcular_multa(hoje)
            if round(na_data or 0.0, 2) < round(hoje_valor or 0.0, 2):
                raise AccessError(_(
                    "Isentar a multa é do gestor. A data %(d)s, anterior a hoje, tira a multa de "
                    "R$ %(v).2f do plano. Cancele com a data de hoje ou peça ao gestor da unidade "
                    "(com o registro do pedido, se houver).") % {
                    "d": dia.strftime("%d/%m/%Y"), "v": hoje_valor})

    def _gz_registrar_cancelamento(self, motivo, multa):
        """Evento de cancelamento e, se houver, a multa com a fatura.

        `multa` é o par (valor, meses) calculado ANTES de desativar.
        A multa sempre gera fatura quando há produto — nunca vai na conta
        de energia, que o associado pode cancelar direto na distribuidora.
        """
        self.ensure_one()
        valor, restantes = multa
        self._gz_evento("cancelamento", motivo=motivo)
        if valor:
            fatura = self._gz_faturar(
                valor, _("Multa por saída antecipada — %s mês(es) "
                         "restante(s)") % restantes)
            self._gz_evento("multa", valor=valor, fatura=fatura,
                            motivo=_("%s mês(es) restante(s)") % restantes)

    # ------------------------------------------------------------------
    # Transferência de titularidade
    # ------------------------------------------------------------------
    # API em Python (assistentes, remessa, ponte dos termos), não RPC: recebe registro e grava em
    # `sudo`; o papel é conferido, mas não a família/unidade dos ids — `@api.private` (INTA4,
    # 16/10/2026, item A.5: pública quando a ponte `gz_contratos_clinica` não está instalada).
    @api.private
    def gz_transferir_titularidade(self, novo, antigo_fica="sai", motivo=None,
                                   motivo_tipo=None, prova=None, prova_nome=None,
                                   termo_novo=None, termo_novo_nome=None):
        """Passa a família para `novo` (vínculo de um dependente).

        O caso que isto resolve: o titular morre ou o casal se separa. A
        cascata (titular sai → dependentes saem) derrubaria a família
        inteira; aqui os dependentes são REAPONTADOS antes. O contrato
        continua — início e permanência são os da família, e ninguém
        recomeça prazo de uso do desconto.

        O2B (onda 2 do ciclo do contrato; C5, SEG-4, BUG-05, D7 — `vinculo_transferencia.py`):
        * só o gestor (ou o administrador do sistema) — o papel é conferido ANTES do `sudo`, e o
          acesso aos dois vínculos também;
        * motivo tipificado (`motivo_tipo`: óbito com a certidão, separação com a declaração,
          "outro" com o texto do gestor) — `prova` em base64;
        * o novo titular assina ANTES: `termo_novo` (base64) é o termo assinado por ele, e vira o
          aceite do contrato na mesma gravação (`aceite_contrato.py`) — nunca "pendente" depois;
        * a UC passa ao vínculo do novo titular (a conta de luz no nome dele; a tarefa "avisar a
          cooperativa" vai aos gestores);
        * trocas e quarentena continuam: o evento "transferencia" guarda o titular anterior, e a
          família é contada pela linhagem; a saída do antigo NÃO gasta troca (`gz_sem_troca`).
        """
        self._gz_exigir_gestor_transferencia()
        self.ensure_one()
        novo = novo.with_env(self.env)
        self.check_access("write")
        novo.check_access("write")
        texto_motivo = self._gz_conferir_transferencia(
            novo, antigo_fica, motivo_tipo, motivo, prova, termo_novo)
        # a trava da família ANTES de ler (a mesma da inclusão e do cancelamento)
        self._gz_travar_familia(self.paciente_id, self.convenio_id)
        antigo = self.paciente_id
        # P1 da onda 1 (porte do 20, D6): a ORDEM respeita o índice "um titular por UC" (não
        # diferido). Antes o novo virava titular com o antigo ainda titular ativo — dois titulares
        # na mesma UC por um instante, e o índice recusava a transferência. Agora: (1) os irmãos
        # apontam o novo; (2) o antigo vira DEPENDENTE do novo; (3) o novo vira titular; (4) se o
        # antigo sai, sai já como dependente (a cascata "titular sai → dependentes saem" não
        # dispara). A conferência da família (`_check_familia_integra`) espera o fim (marca do
        # servidor `gz_transferencia_em_curso`) e roda uma vez na família inteira.
        sistema = {"gz_transferencia": MARCA, "gz_transferencia_em_curso": MARCA}
        Vinc = self.with_context(**sistema).sudo()
        irmaos = Vinc.search([
            ("titular_id", "=", self.paciente_id.id),
            ("convenio_id", "=", self.convenio_id.id),
            ("ativo", "=", True), ("id", "not in", (novo | self).ids),
        ])
        inicio = self.data_inicio_contrato or self.data_adesao
        # O2B (C5): a UC da família vai com a titularidade (o vínculo do novo passa a ser o da UC)
        da_uc = {}
        if self.uc_id:
            da_uc["uc_id"] = self.uc_id.id
        if self.numero_identificacao:
            da_uc["numero_identificacao"] = self.numero_identificacao
        irmaos.write({"titular_id": novo.paciente_id.id})
        self.with_context(**sistema).sudo().write({
            "tipo_titularidade": "dependente", "titular_id": novo.paciente_id.id})
        novo.with_context(**sistema).sudo().write(dict({
            "tipo_titularidade": "titular", "titular_id": False,
            "data_inicio_contrato": inicio,
        }, **da_uc))
        if antigo_fica != "dependente":
            self.with_context(**sistema).sudo().write({"ativo": False})
        (novo | irmaos | self).sudo()._check_familia_integra()
        texto = _("Titularidade passou de %(de)s para %(para)s. Motivo: %(m)s") % {
            "de": antigo.name, "para": novo.paciente_id.name, "m": texto_motivo}
        elo = {"gz_titular_anterior_id": antigo.id, "gz_motivo_transferencia": motivo_tipo}
        for v in novo | irmaos | self:
            v._gz_evento("transferencia", motivo=texto, titular=novo.paciente_id, extra=elo)
        if antigo_fica != "dependente":
            # N4 (porte do 20, BUG-CLI-03): quem sai na transferência SAI — evento de exclusão, que
            # a família NÃO escolheu: não gasta troca (`gz_sem_troca`)
            self._gz_evento("exclusao", motivo=texto, titular=novo.paciente_id, sem_troca=True)
        # as provas ficam no vínculo do novo titular (anexos soltos: não se trocam nem se apagam)
        rotulo = dict(self.env["gz.clinica.vinculo.evento"]._fields[
            "gz_motivo_transferencia"].selection).get(motivo_tipo, "")
        if prova:
            novo._gz_transferencia_anexar(
                prova, _("Transferência — %(m)s — %(a)s") % {
                    "m": rotulo.split(" (")[0], "a": prova_nome or "documento"},
                _("Prova da transferência de %(de)s para %(para)s") % {
                    "de": antigo.name, "para": novo.paciente_id.name})
        # o termo assinado pelo novo titular vira o ACEITE dele (`aceite_contrato.py`)
        novo._gz_transferencia_avisar_cooperativa(antigo)
        return novo

    # ------------------------------------------------------------------
    # Parentesco do dependente
    # ------------------------------------------------------------------
    # Obra 0512 (regra do dependente, dono 05/12/2026): a "idade máxima do dependente" SAIU do
    # sistema (nunca foi usada: os 6 planos com 0, nenhum evento de idade). Dependente é qualquer
    # um que o titular inclua e nunca sai sozinho. Saíram a rotina diária, o aviso da entrada
    # (CLI-8) e os campos do plano; os tipos de evento `aviso_idade`/`saida_idade` ficam (histórico).
    def _gz_parentesco(self):
        """O parentesco deste dependente com o titular (código do pedido: "filho", "outro"...), ou
        False quando não se sabe (o cadastro feito direto no Odoo). Ponto de contribuição: o
        módulo que guarda o pedido responde (`gz_portal_recepcao`, que o mostra nos fluxos do
        balcão)."""
        self.ensure_one()
        return False

    def action_gz_cancelar_contrato(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window",
                "name": _("Cancelar contrato"),
                "res_model": "gz.clinica.contrato.cancelar.wizard",
                "view_mode": "form", "target": "new",
                "context": {"default_vinculo_id": self.id}}

    def action_gz_transferir_titularidade(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window",
                "name": _("Transferir titularidade"),
                "res_model": "gz.clinica.contrato.transferir.wizard",
                "view_mode": "form", "target": "new",
                "context": {"default_vinculo_id": self.id}}

    # ------------------------------------------------------------------
    # Utilitários
    # ------------------------------------------------------------------
    @api.model
    def _gz_plano_da_familia(self, titular_id, convenio_id):
        """Plano congelado no vínculo ATIVO do titular neste convênio."""
        if not (titular_id and convenio_id):
            return self.env["gz.clinica.plano.comercial"]
        return self.sudo().search([
            ("paciente_id", "=", titular_id),
            ("convenio_id", "=", convenio_id),
            ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True),
        ], limit=1).plano_id

    @api.model
    def _gz_conferir_retroativo(self, data_adesao, convenio=None):
        """Adesão retroativa só pelo ADMINISTRADOR DO ODOO (22/09/2026).

        O prazo para uso do desconto conta da adesão: com a data livre, a
        recepção incluía alguém "desde o ano passado" e o desconto valia
        na hora. Retroagir tem uso legítimo — cadastrar quem já era
        associado —, e é decisão do administrador geral.

        `base.group_system`, e NÃO `gz_clinica.group_gestor`: o
        "Administrador da Clínica" é atribuível em Configurações →
        Usuários e pode entrar em perfis que a clínica monta
        (`gz_perfil_acesso`, `implied_ids` editável na tela). Operação
        sensível não pode ser delegável por configuração.
        """
        data = fields.Date.to_date(data_adesao) if data_adesao else False
        if not data or data >= self._gz_hoje_do_vinculo(convenio):
            return
        if self.env.is_superuser() or self.env.user.has_group(
                "base.group_system"):
            return
        raise UserError(_(
            "Adesão com data passada (%s) só pode ser registrada pelo "
            "administrador do sistema. A data de adesão define quando o "
            "desconto passa a valer — retroagir antecipa o benefício."
        ) % data.strftime("%d/%m/%Y"))

    def _gz_evento(self, tipo, motivo=None, valor=0.0, eh_troca=False,
                   fatura=None, titular=None, sem_troca=False, extra=None):
        self.ensure_one()
        return self.env["gz.clinica.vinculo.evento"].sudo().create(dict({
            "vinculo_id": self.id, "paciente_id": self.paciente_id.id,
            "titular_id": (titular or self.titular_id
                           or self.paciente_id).id,
            "convenio_id": self.convenio_id.id,
            "plano_id": self.plano_id.id or False, "tipo": tipo,
            "motivo": motivo or False, "valor": valor or 0.0,
            "eh_troca": eh_troca, "gz_sem_troca": bool(sem_troca),
            "fatura_id": fatura.id if fatura else False,
        }, **(extra or {})))

    def _gz_cobrar_taxa(self, valor, descricao):
        """Taxa de adesão/inclusão: fatura só se o plano cobra na recepção."""
        self.ensure_one()
        if valor and self.plano_id.cobrar_taxas_em == "recepcao":
            return self._gz_faturar(valor, descricao)
        return False

    def _gz_produto_da_taxa(self):
        """O produto com que a cobrança deste vínculo é faturada (o "produto de taxas" do plano).
        BUG-7 (C3): o dono da pergunta "dá para faturar?" — sem ele, `_gz_faturar` não lança
        nada, e a prévia da saída com multa recusa antes (`familia_motor`)."""
        self.ensure_one()
        return self.sudo().plano_id.produto_taxa_id

    def _gz_faturar(self, valor, descricao):
        """Fatura em RASCUNHO no titular — a recepção confere e confirma."""
        self.ensure_one()
        produto = self._gz_produto_da_taxa()
        if not (valor and produto):
            return False
        titular = self.titular_id or self.paciente_id
        # CLI-1 / FIX-8 (pacote 0811p, 12/11/2026; no 20, BUG-CLI-05): a fatura nasce na unidade
        # que presta — a "Filial que atende" do convênio —, não na empresa ativa de quem clica (o
        # gestor que conferia a multa com outra unidade no seletor lançava receita e nota no CNPJ
        # errado). Convênio sem filial (válido em todas): a empresa ativa, como antes.
        empresa = self.convenio_id.sudo().convenio_company_id or self.env.company
        return self.env["account.move"].sudo().with_company(empresa).create({
            "move_type": "out_invoice", "partner_id": titular.id, "company_id": empresa.id,
            "invoice_date": self._gz_hoje_do_vinculo(),
            "invoice_origin": _("Convênio %s") % self.convenio_id.name,
            "invoice_line_ids": [(0, 0, {
                "product_id": produto.id,
                "name": "%s — %s" % (descricao, self.paciente_id.name),
                "quantity": 1, "price_unit": valor})],
        })


class ConvenioPrecoComPrazo(models.Model):
    """O prazo para uso do desconto entra na FONTE ÚNICA de preço.

    Portal, API, orçamento odontológico e atendimento chamam
    `gz_preco_para` — então mostram "desconto a partir de…" sem mudar
    mais nada. Durante o prazo, o preço é o particular: atendimento
    normal, sem bloqueio.
    """
    _inherit = "gz.clinica.convenio.coparticipacao"

    @api.private
    @api.model
    def gz_preco_para(self, paciente, procedimento, data=None, vinculo=None):
        resultado = super().gz_preco_para(
            paciente, procedimento, data, vinculo=vinculo)
        if not resultado.get("regra_id") or not paciente:
            return resultado
        data = fields.Date.to_date(data) or self._gz_hoje_local()
        # O MESMO vínculo que deu a regra (T4, 12/10/2026). Antes era uma
        # busca própria com `limit=1`: com dois vínculos no mesmo
        # convênio, o prazo podia vir da carteirinha errada.
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().browse(
            resultado.get("vinculo_id"))
        liberado = vinculo.gz_desconto_liberado_em(procedimento) \
            if vinculo else False
        if liberado and data < liberado:
            particular = resultado["valor_particular"]
            resultado.update({
                "tipo": "particular", "valor_associado": particular,
                "valor_beneficio": 0.0, "regra_id": False,
                "disponivel_em": liberado,
                "texto": _("Desconto disponível a partir de %s") %
                liberado.strftime("%d/%m/%Y"),
            })
        return resultado


class ResPartnerConvenioPlano(models.Model):
    _inherit = "res.partner"

    plano_comercial_ids = fields.One2many(
        "gz.clinica.plano.comercial", "convenio_id",
        string="Planos comerciais", help="Versões do plano comercial deste convênio. A mais recente vigente vale para novas adesões.")
    gz_evento_contrato_ids = fields.One2many(
        "gz.clinica.vinculo.evento", "paciente_id",
        string="Histórico do contrato", help="Tudo o que aconteceu no contrato desta pessoa. Não se altera nem se apaga.")

    # ── Aviso do contrato no cadastro (22/09/2026) ─────────────────
    # A recepção vê o estado ANTES de agir, em vez de descobrir pela
    # recusa: azul = explicativo, amarelo = atenção, vermelho = bloqueio.
    gz_contrato_alerta_nivel = fields.Selection(
        [("info", "Informativo"), ("warning", "Atenção"),
         ("danger", "Bloqueio")], compute="_compute_gz_contrato_alerta",
        help="Nível do aviso do contrato: azul explica, amarelo pede "
             "atenção, vermelho indica que a próxima ação será recusada.")
    gz_contrato_alerta_texto = fields.Html(
        compute="_compute_gz_contrato_alerta", sanitize=False,
        help="Situação do contrato desta pessoa: trocas, permanência e "
             "prazo para uso do desconto.")

    def _compute_gz_contrato_alerta(self):
        """Buscas EM LOTE para o conjunto, distribuídas em memória.

        Regra `test_compute_nao_consulta_por_registro` (gz_padroes): a
        primeira versão consultava vínculos e eventos por pessoa.
        """
        hoje = hoje_da_unidade(self.env)      # R1: a unidade ativa (o aviso é da pessoa)
        agora = fields.Datetime.now()
        Vinc = self.env["gz.clinica.paciente.convenio"].sudo()
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        ordem = {"info": 1, "warning": 2, "danger": 3}
        ids = [i for i in self.ids if isinstance(i, int)]
        vinculos = Vinc.search([("paciente_id", "in", ids),
                                ("ativo", "=", True)]) if ids else Vinc
        meses = max(vinculos.mapped("plano_id.trocas_periodo_meses") or [0])
        eventos = Evento.search([
            ("titular_id", "in", ids),
            ("tipo", "in", ("exclusao", "inclusao")),
            ("data", ">=", agora - relativedelta(months=meses)),
        ], order="data asc") if ids else Evento
        # Limites de uso — também EM LOTE: uma busca de consultas e uma
        # de procedimentos incluídos do mês para o conjunto.
        planos = vinculos.mapped("plano_id")
        dias_faltas = max(planos.mapped("faltas_periodo_dias") or [0])
        consultas = self.env["gz.clinica.consulta"].sudo().search([
            ("paciente_id", "in", ids),
            "|", "&", ("estado", "=", "falta"),
            ("data_hora", ">=", agora - relativedelta(days=dias_faltas)),
            "&", ("estado", "=", "agendada"), ("data_hora", ">=", agora),
        ]) if ids and planos else self.env["gz.clinica.consulta"]
        inicio_mes = fields.Datetime.to_datetime(hoje.replace(day=1))
        incluidos = self.env["gz.clinica.consulta.procedimento"].sudo().search([
            ("consulta_id.paciente_id", "in", ids),
            ("consulta_id.data_hora", ">=", inicio_mes),
            ("consulta_id.data_hora", "<",
             inicio_mes + relativedelta(months=1)),
            ("consulta_id.estado", "!=", "cancelada"),
            ("tipo_valor", "=", "incluido"),
        ]) if ids and any(planos.mapped("teto_incluidos_mes")) \
            else self.env["gz.clinica.consulta.procedimento"]
        for parceiro in self:
            linhas, nivel = [], False
            plano_pessoa = vinculos.filtered(
                lambda x: x.paciente_id.id == parceiro.id
                and x.plano_id)[:1].plano_id
            if plano_pessoa:
                linhas += self._gz_linhas_limites(
                    parceiro, plano_pessoa, consultas, incluidos, agora)
            for v in vinculos.filtered(
                    lambda x: x.paciente_id.id == parceiro.id):
                plano = v.plano_id
                if not plano:
                    continue
                if v.tipo_titularidade == "titular":
                    desde = agora - relativedelta(
                        months=plano.trocas_periodo_meses)
                    inicio = v.data_inicio_contrato or v.data_adesao
                    if inicio and fields.Datetime.to_datetime(inicio) > desde:
                        desde = fields.Datetime.to_datetime(inicio)
                    da_familia = eventos.filtered(
                        lambda e: e.titular_id.id == parceiro.id
                        and e.convenio_id == v.convenio_id
                        and e.data >= desde)
                    trocas = da_familia.filtered(
                        lambda e: e.tipo == "inclusao" and e.eh_troca)
                    if trocas and len(trocas) >= plano.trocas_max:
                        libera = (trocas[0].data + relativedelta(
                            months=plano.trocas_periodo_meses)).date()
                        # S1 (sabatina do dono, 06/12): sem troca, quem entra no lugar de alguém
                        # NÃO é recusado — entra a mais, com a taxa de inclusão
                        texto = _("Trocas esgotadas (%(n)s de %(m)s) até %(d)s: quem entrar no "
                                  "lugar de quem saiu conta como inclusão a mais, com a taxa de "
                                  "inclusão do plano.") % {
                            "n": len(trocas), "m": plano.trocas_max,
                            "d": libera.strftime("%d/%m/%Y")}
                        linhas.append(("warning", texto))
                    elif trocas:
                        linhas.append(("warning", _(
                            "A família usou %(n)s de %(m)s troca(s) nos "
                            "últimos %(p)s meses.") % {
                            "n": len(trocas), "m": plano.trocas_max,
                            "p": plano.trocas_periodo_meses}))
                    if v.aceite_estado != "aceito":
                        linhas.append(("warning", _(
                            "Contrato sem aceite registrado: a multa por "
                            "saída antecipada não é cobrada. Use "
                            "\"Registrar aceite\" no convênio.")))
                    if v.gz_permanencia_ate and v.gz_permanencia_ate > hoje:
                        linhas.append(("info", _(
                            "Permanência mínima até %s — sair antes gera a "
                            "multa do plano.") %
                            v.gz_permanencia_ate.strftime("%d/%m/%Y")))
                dias = max([p.dias for p in plano.prazo_ids] or [0])
                if dias and v.data_adesao:
                    fim = v.data_adesao + relativedelta(days=dias)
                    if fim > hoje:
                        linhas.append(("warning", _(
                            "Em prazo para uso do desconto até %s: "
                            "procedimentos do prazo saem pelo preço "
                            "particular.") % fim.strftime("%d/%m/%Y")))
            for lv, _t in linhas:
                if not nivel or ordem[lv] > ordem[nivel]:
                    nivel = lv
            parceiro.gz_contrato_alerta_nivel = nivel
            parceiro.gz_contrato_alerta_texto = Markup("<br/>").join(
                escape(t) for _lv, t in linhas) if linhas else False

    @api.model
    def _gz_linhas_limites(self, parceiro, plano, consultas, incluidos, agora):
        """Avisos dos limites de uso — dados já buscados em lote."""
        linhas = []
        if plano.faltas_max:
            desde = agora - relativedelta(days=plano.faltas_periodo_dias)
            faltas = len(consultas.filtered(
                lambda c: c.paciente_id == parceiro and c.estado == "falta"
                and c.data_hora >= desde))
            if faltas >= plano.faltas_max:
                linhas.append(("danger", _(
                    "Agendamento pelo portal suspenso: %(n)s falta(s) nos "
                    "últimos %(d)s dias. A recepção continua marcando.") % {
                    "n": faltas, "d": plano.faltas_periodo_dias}))
            elif faltas:
                linhas.append(("warning", _(
                    "%(n)s falta(s) nos últimos %(d)s dias — com %(m)s, o "
                    "portal suspende o agendamento.") % {
                    "n": faltas, "d": plano.faltas_periodo_dias,
                    "m": plano.faltas_max}))
        if plano.consultas_futuras_max:
            futuras = len(consultas.filtered(
                lambda c: c.paciente_id == parceiro
                and c.estado == "agendada"))
            if futuras >= plano.consultas_futuras_max:
                linhas.append(("warning", _(
                    "%(n)s consulta(s) marcada(s): o limite do plano. Pelo "
                    "portal não marca outra; a recepção pode.") % {
                    "n": futuras}))
        if plano.teto_incluidos_mes:
            usados = sum(incluidos.filtered(
                lambda p: p.consulta_id.paciente_id == parceiro
                and (not plano.teto_procedimento_ids
                     or p.procedimento_id in plano.teto_procedimento_ids)
            ).mapped("quantidade"))
            if usados >= plano.teto_incluidos_mes:
                linhas.append(("warning", _(
                    "Teto de incluídos do mês atingido (%(u)s de %(t)s): os "
                    "próximos saem pelo preço particular.") % {
                    "u": int(usados), "t": plano.teto_incluidos_mes}))
            elif usados:
                linhas.append(("info", _(
                    "Incluídos usados no mês: %(u)s de %(t)s.") % {
                    "u": int(usados), "t": plano.teto_incluidos_mes}))
        return linhas

    def unlink(self):
        """Paciente com histórico de contrato se ARQUIVA.

        Excluir levaria o histórico junto — e apagar o dependente que
        saiu zeraria a contagem de trocas da família. Mesma regra de
        quem tem prontuário.
        """
        if self.sudo().filtered("gz_evento_contrato_ids"):
            raise UserError(_(
                "Este cadastro tem histórico de contrato no convênio e não "
                "se apaga — arquive-o. O histórico é o que prova trocas, "
                "cancelamentos e multas."))
        return super().unlink()
