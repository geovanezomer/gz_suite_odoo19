# -*- coding: utf-8 -*-
"""FR8 (pedidos do dono, 24/10/2026) — o que a Gestão de Contratos ganha nesta rodada:

1. **"Aprovar e abrir o próximo"** (a rota em `controllers/acoes.py`): aprova e abre o próximo de
   "Para conferir" na MESMA ordem da lista (`_gz_proximo_conferir`).
2. **"Meu dia"** no topo da área (`_gz_meu_dia`): cartões só do que tem algo — vencidos, para
   ligar, aguardando papel assinado (`_gz_dom_aguardando_papel` → o domínio da FR9,
   `_gz_rc_dominio_aguarda_papel`; abre o "Esperando" no filtro "Termo em papel") e, no dia de envio do convênio (`gz_rc_dia_envio`, padrão sexta),
   "Hoje é dia de enviar o pacote à <cooperativa>" (só se houver contrato "A enviar").
3. **Esperando → Ligar**: o pedido do "Esperando" parado há mais dias que o prazo da unidade passa
   para "Ligar" com "Atrasado há N dias". O prazo é o que JÁ existe no autoatendimento:
   `res.company.gz_adesao_parado_dias` ("Termo parado há (dias)", padrão 3; 0 desliga) — o mesmo
   número que faz a rotina avisar a equipe "para ligar para a família". A conta usa os MESMOS
   carimbos de `_gz_parado_movimentacao` (identificou, enviou, alterou, reenviou) + o "devolvido ao
   associado" da área.
4. e 5. **A tela "Ligar" única** com o roteiro da unidade (`gz_rc_roteiro_atrasado`,
   `gz_rc_roteiro_retencao`; {nome}, {unidade}, {convenio}, {pedido}) e os resultados (os atos em
   `models/acoes.py`, `_gz_ligacao`; a retenção do cancelamento em `_gz_retencao`). "Não atendeu"
   esconde de "Ligar" até amanhã (`gz_rc_ligar_depois`, a data da UNIDADE); o pedido continua no
   "Esperando" (nunca some de todas as abas).
6. **O ciclo com a cooperativa** (dono, 24/10 09:33; sem importação da lista de retorno): "A
   enviar" → "Enviado em dd/mm", em `gz.recepcao.cooperativa`, UMA linha por evento do vínculo (o
   evento é imutável no `gz_clinica`). Obra 0811, item 2: a marca vem SÓ do "Sim, enviei" do
   relatório baixado (`exportacao.py` → `gz.recepcao.relatorio._gz_marcar_enviado`, o ponto único),
   com quem, quando e de qual arquivo (`exportacao_id`); baixar não marca nada. Os ciclos antigos,
   marcados pelo download antes da obra, ficam sem `exportacao_id` (não há como saber se foram
   enviados). A aba Auditoria virou "quem fez o quê" (O5, `models/auditoria.py`).
"""
import re
from datetime import timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Domain

from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos
from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro

# ── 3. os carimbos do "parado" (os de `_gz_parado_movimentacao` + o devolvido da área) ──────────
CARIMBOS_ESPERANDO = ("identificada_em", "primeiro_envio_em", "enviada_em", "alterada_em",
                      "reenvio_assinatura_em", "gz_rc_devolvido_em")

# ── 5. roteiros e motivos (padrões; editáveis por unidade) ───────────────────────────────────
ROTEIRO_ATRASADO_PADRAO = (
    "Olá, {nome}! Aqui é da recepção da {unidade}. Estou ligando sobre o seu contrato do "
    "convênio {convenio} (pedido {pedido}): falta só um passo para ele ficar pronto. Posso te "
    "ajudar agora? Se preferir, reenvio o link no seu WhatsApp ou você passa aqui na unidade.")
ROTEIRO_RETENCAO_PADRAO = (
    "Olá, {nome}! Aqui é da recepção da {unidade}. Recebemos o seu pedido para cancelar o "
    "convênio {convenio}. Antes, posso entender o motivo? Muitas vezes dá para resolver: tirar uma "
    "dúvida sobre o uso, incluir ou tirar um dependente. Se você preferir mesmo cancelar, eu "
    "registro o seu pedido hoje.")
VARIAVEIS_ROTEIRO = ("nome", "unidade", "convenio", "pedido")
ROTEIRO_MAX = 800
MOTIVOS_DECLINIO_PADRAO = ("Achou caro", "Não vai usar agora", "Já tem outro plano ou convênio",
                           "Mudou de cidade", "Não quis dizer", "Outro motivo")
MOTIVOS_MAX = 12
MOTIVO_ROTULO_MAX = 60
DECLINIO_TEXTO_MAX = 200

# ── 2. o dia de envio à cooperativa (no convênio) ────────────────────────────────────────────
DIAS_SEMANA = [("0", "Segunda-feira"), ("1", "Terça-feira"), ("2", "Quarta-feira"),
               ("3", "Quinta-feira"), ("4", "Sexta-feira"), ("5", "Sábado"), ("6", "Domingo")]

# ── 6. a aba Auditoria ──────────────────────────────────────────────────────────────────────
COOP_JANELA_DIAS = 180
COOP_LINHAS_TELA = 200
#: FR11 (dono, 24/10 13:31): sem o "Autorizado" na tela — o estado é só "A enviar" / "Enviado"
ESTADOS_COOP = (("a_enviar", "A enviar"), ("enviado", "Enviado"))


def _texto_lista(texto, padrao, maximo, rotulo_max):
    """As linhas não vazias de um campo "uma opção por linha" (ou o padrão)."""
    linhas = [" ".join(linha.split())[:rotulo_max] for linha in (texto or "").splitlines()]
    linhas = [linha for linha in linhas if linha]
    return tuple(linhas[:maximo]) or tuple(padrao)


class ResCompanyFR8(models.Model):
    _inherit = "res.company"

    gz_rc_roteiro_atrasado = fields.Text(
        "Roteiro — pedido atrasado",
        help="O texto sugerido na tela \"Ligar\" para o pedido atrasado (esperando o associado). "
             "Variáveis: {nome} (primeiro nome do titular), {unidade}, {convenio} e {pedido}. Em "
             "branco: o padrão.")
    gz_rc_roteiro_retencao = fields.Text(
        "Roteiro de retenção — cancelamento",
        help="O texto sugerido na tela \"Ligar\" quando o associado pediu o cancelamento. "
             "Variáveis: {nome}, {unidade}, {convenio} e {pedido}. Em branco: o padrão.")
    gz_rc_motivos_declinio = fields.Text(
        "Motivos de \"declinou do contrato\"",
        help="Um motivo por linha (até 12): a lista que a recepcionista escolhe quando o associado "
             "atende e declina do contrato. Em branco: a lista padrão.")
    gz_rc_coop_desde = fields.Date(
        "Auditoria: acompanhar a partir de",
        help="A aba \"Auditoria\" da Gestão de Contratos mostra os contratos com dependente a "
             "partir desta data (e no máximo os últimos 180 dias). Use o dia em que a unidade "
             "começou a controlar o envio pela área, para o que foi enviado antes não aparecer como "
             "\"A enviar\". Gravado sozinho na instalação; em branco: os últimos 180 dias.")

    @api.constrains("gz_rc_roteiro_atrasado", "gz_rc_roteiro_retencao")
    def _check_gz_rc_roteiros(self):
        for empresa in self:
            for campo in ("gz_rc_roteiro_atrasado", "gz_rc_roteiro_retencao"):
                texto = empresa[campo] or ""
                if len(texto) > ROTEIRO_MAX:
                    raise ValidationError(self.env._(
                        "O \"%(c)s\" tem %(n)s caracteres; o limite é %(m)s.",
                        c=empresa._fields[campo].string, n=len(texto), m=ROTEIRO_MAX))
                desconhecidas = set(re.findall(r"\{(\w+)\}", texto)) - set(VARIAVEIS_ROTEIRO)
                if desconhecidas:
                    raise ValidationError(self.env._(
                        "Variável desconhecida no \"%(c)s\": %(v)s. Use {nome}, {unidade}, "
                        "{convenio} ou {pedido}.", c=empresa._fields[campo].string,
                        v=", ".join("{%s}" % v for v in sorted(desconhecidas))))

    @api.constrains("gz_rc_motivos_declinio")
    def _check_gz_rc_motivos_declinio(self):
        for empresa in self:
            linhas = [linha for linha in (empresa.gz_rc_motivos_declinio or "").splitlines()
                      if linha.strip()]
            if len(linhas) > MOTIVOS_MAX:
                raise ValidationError(self.env._(
                    "Use até %s motivos de \"declinou\" (um por linha).", MOTIVOS_MAX))
            if any(len(linha.strip()) > MOTIVO_ROTULO_MAX for linha in linhas):
                raise ValidationError(self.env._(
                    "Cada motivo de \"declinou\" pode ter até %s caracteres.", MOTIVO_ROTULO_MAX))

    @api.model
    def _gz_rc_coop_gravar_desde(self):
        """Na instalação/-u (`data/fr8.xml`; conselho, 24/10, como o corte do arquivo diário da
        FR7): o "Auditoria: acompanhar a partir de" de cada unidade ainda vazia vira hoje (a data
        da unidade) — o que foi enviado antes não aparece "A enviar". O admin pode mudar depois."""
        for empresa in self.sudo().search([("gz_rc_coop_desde", "=", False)]):
            empresa.gz_rc_coop_desde = empresa._gz_hoje()
        return True

    def _gz_rc_motivos_declinio(self):
        self.ensure_one()
        return _texto_lista(self.sudo().gz_rc_motivos_declinio, MOTIVOS_DECLINIO_PADRAO,
                            MOTIVOS_MAX, MOTIVO_ROTULO_MAX)

    def _gz_rc_roteiro(self, contexto, nome, convenio, pedido):
        """O roteiro da tela "Ligar" com as variáveis trocadas. FR11: o texto é GLOBAL (um para as
        cinco empresas, em HTML) e vem de `models/fr11.py`; os campos por unidade acima ficam sem
        uso (só foram lidos uma vez, na migração para o global)."""
        self.ensure_one()
        from .fr11 import roteiro_html
        return roteiro_html(self.env, contexto, {
            "nome": nome or "", "pedido": pedido or "",
            "unidade": self._gz_adesao_nome_unidade() or "", "convenio": convenio or ""})


class ResConfigSettingsFR8(models.TransientModel):
    _inherit = "res.config.settings"

    gz_rc_motivos_declinio = fields.Text(related="company_id.gz_rc_motivos_declinio",
                                         readonly=False)
    gz_rc_coop_desde = fields.Date(related="company_id.gz_rc_coop_desde", readonly=False)


class ResPartnerConvenioFR8(models.Model):
    _inherit = "res.partner"

    gz_rc_dia_envio = fields.Selection(
        DIAS_SEMANA, "Relatório de inclusão: dia de envio à cooperativa", default="4",
        help="Neste dia da semana, o \"Meu dia\" da Gestão de Contratos lembra a recepção de "
             "enviar o relatório das inclusões à cooperativa; na segunda-feira seguinte, a área "
             "pergunta se ele foi enviado.")


class GzClinicaAdesaoFR8(models.Model):
    _inherit = "gz.clinica.adesao"

    gz_rc_ligar_depois = fields.Date(
        "Ligar de novo a partir de", readonly=True, copy=False,
        help="Gestão de Contratos: a ligação de hoje foi registrada (\"não atendeu\" ou \"fechou\"): "
             "o pedido sai da aba \"Ligar\" até esta data (a data da unidade).")


class GzRecepcaoCooperativa(models.Model):
    """O ciclo de um evento do contrato com a cooperativa: enviado (obra 0811: pelo "Sim, enviei"
    do relatório baixado, `exportacao_id`). Nasce e muda SÓ pelo servidor (a área, em `sudo`); não
    se apaga (é o que prova quando foi enviado). FR11: o "autorizado" ficou sem uso."""
    _name = "gz.recepcao.cooperativa"
    _description = "Gestão de Contratos: envio à cooperativa"
    _order = "id desc"
    _rec_name = "evento_id"

    evento_id = fields.Many2one("gz.clinica.vinculo.evento", "Evento do contrato", required=True,
                                readonly=True, index=True, ondelete="restrict")
    empresa_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True,
                                 index=True)
    convenio_id = fields.Many2one("res.partner", "Convênio", readonly=True, index=True)
    enviado_em = fields.Datetime("Enviado à cooperativa em", readonly=True)
    enviado_por_id = fields.Many2one("res.users", "Enviado por", readonly=True,
                                     ondelete="restrict")
    # obra 0811 (item 2): o arquivo baixado cujo "Sim, enviei" marcou este ciclo (vazio nos antigos,
    # marcados pelo download)
    exportacao_id = fields.Many2one("gz.recepcao.exportacao", "Envio confirmado (arquivo)",
                                    readonly=True, index=True, ondelete="restrict")
    # FR11: sem uso (a marca à mão saiu da tela); a coluna fica (não se apaga dado)
    autorizado_em = fields.Date("Autorizado pela cooperativa em (sem uso)", readonly=True)
    autorizado_por_id = fields.Many2one("res.users", "Autorização marcada por (sem uso)",
                                        readonly=True,
                                        ondelete="restrict")

    _evento_unico = models.Constraint("UNIQUE(evento_id)",
                                      "Cada evento do contrato tem um ciclo só.")

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            raise AccessError(self.env._("O envio à cooperativa é marcado só pela Gestão de "
                                         "Contratos."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise AccessError(self.env._("O envio à cooperativa é marcado só pela Gestão de "
                                         "Contratos."))
        return super().write(vals)

    def unlink(self):
        raise UserError(self.env._("O registro de envio à cooperativa não se apaga."))

    @api.model
    def _gz_garantir(self, unidade, eventos):
        """As linhas de ciclo dos `eventos` (criadas as que faltam), com a trava da unidade (duas
        exportações ao mesmo tempo não criam a mesma linha duas vezes)."""
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s, %s)", (8551, unidade.id))
        existentes = self.sudo().search([("evento_id", "in", eventos.ids)])
        faltam = eventos - existentes.evento_id
        novas = self.sudo().create([{"evento_id": evento.id, "empresa_id": unidade.id,
                                     "convenio_id": evento.convenio_id.id or False}
                                    for evento in faltam]) if faltam else self.browse()
        return existentes | novas


class GzRecepcaoConsultaFR8(models.AbstractModel):
    _inherit = "gz.recepcao.consulta"

    # ── 1. o próximo de "Para conferir" ─────────────────────────────────
    @api.model
    def _gz_proximo_conferir(self, unidade, atual):
        """O próximo pedido de "Para conferir" da unidade, na MESMA ordem da lista (o vencido e o
        mais antigo primeiro), sem o que acabou de ser aprovado."""
        return self.env["gz.clinica.adesao"].search(
            # FR15: o próximo PRONTO para aprovar (o que ainda deve foto não se aprova)
            self._gz_dominio_aba(unidade, "conferir", "prontos") & Domain("id", "!=", atual.id),
            order=self.ORDEM_ABA["conferir"], limit=1)

    # ── 3. o atrasado do "Esperando" ────────────────────────────────────
    @api.model
    def _gz_dias_ligar(self, unidade):
        """O prazo da unidade (o "Termo parado há (dias)" do autoatendimento); 0 desliga."""
        return max(unidade.sudo().gz_adesao_parado_dias or 0, 0)

    @api.model
    def _gz_dom_atrasado(self, unidade, agora=None):
        """Parado há mais dias que o prazo: NENHUM carimbo do processo depois do limite."""
        dias = self._gz_dias_ligar(unidade)
        if not dias:
            return Domain.FALSE
        limite = (agora or fields.Datetime.now()) - timedelta(days=dias)
        dominio = Domain("create_date", "<", limite)
        for campo in CARIMBOS_ESPERANDO:
            dominio &= Domain(campo, "=", False) | Domain(campo, "<", limite)
        return dominio

    @api.model
    def _gz_dom_ligar_hoje(self, unidade):
        """Sem ligação registrada que adiou para depois de hoje (a data da UNIDADE)."""
        return Domain("gz_rc_ligar_depois", "=", False) \
            | Domain("gz_rc_ligar_depois", "<=", unidade._gz_hoje())

    @api.model
    def _gz_dom_vencido(self, agora=None):
        return Domain("atrasada", "=", True) \
            | Domain("prazo_em", "<=", agora or fields.Datetime.now())

    @api.model
    def _gz_esperando_desde(self, pedido):
        carimbos = [pedido[campo] for campo in CARIMBOS_ESPERANDO if pedido[campo]]
        return max(carimbos) if carimbos else pedido.create_date

    @api.model
    def _gz_atrasado_dias(self, unidade, pedido, agora=None):
        """Há quantos dias o pedido do "Esperando" está parado, se passou do prazo (senão 0)."""
        agora = agora or fields.Datetime.now()
        if not pedido or not pedido.filtered_domain(
                self._gz_dom_ligar_base(unidade) & self._gz_dom_atrasado(unidade, agora)):
            return 0
        return max((agora - self._gz_esperando_desde(pedido)).days, 1)

    @api.model
    def _gz_dom_aguardando_papel(self, unidade):
        """O "aguardando papel assinado" da FR9 (`_gz_rc_dominio_aguarda_papel`): o contrato salvo
        para assinatura em papel, ainda sem o termo assinado anexado."""
        return self.env["gz.clinica.adesao"]._gz_rc_dominio_aguarda_papel()

    # ── 5. a tela "Ligar" ──────────────────────────────────────────────
    @api.model
    def _gz_pode_ligar(self, unidade, pedido, agora=None):
        """O pedido aceita o registro de uma ligação: está em "Ligar" ou é um atrasado (a ficha)."""
        agora = agora or fields.Datetime.now()
        falha = Domain("aviso_falhou", "=", True) \
            & Domain("estado", "not in", ("concluida", "cancelada"))
        return bool(pedido.filtered_domain(
            Domain("company_id", "=", unidade.id)
            & (falha | (self._gz_dom_ligar_base(unidade) & self._gz_dom_atrasado(unidade, agora))
               | self._gz_dom_ligar_conferencia(unidade, agora))
            & ~self.env["gz.clinica.adesao"]._gz_rc_dominio_aguarda_papel()))

    @api.model
    def _gz_contexto_ligacao(self, unidade, pedido):
        if self._gz_atrasado_dias(unidade, pedido):
            return "atrasado"
        if pedido.aviso_falhou:
            return "falha"
        # V7: a conferência vencida (o "Para conferir" que também está no "Ligar")
        return "conferencia" if pedido.filtered_domain(
            self._gz_dom_ligar_conferencia(unidade)) else "falha"

    @api.model
    def _gz_convenio_nome(self, convenio):
        return nome_seguro(convenio.gz_adesao_nome or convenio.name or "") if convenio else ""

    @api.model
    def _gz_ligar_tela(self, unidade, pedido):
        """O que a tela "Ligar" de um PEDIDO mostra (sem o telefone: ele vem do clique)."""
        acao = self.env["gz.recepcao.acao"]
        contexto = self._gz_contexto_ligacao(unidade, pedido)
        dias = self._gz_atrasado_dias(unidade, pedido)
        if dias:
            _filtro, falta = self._gz_situacao_esperando(pedido)
            motivo = "Atrasado há %d dia%s · %s" % (dias, "" if dias == 1 else "s", falta)
        else:
            motivo = self._gz_linha_ligar(pedido, fields.Datetime.now(), None)["motivo"]
        nome = primeiro_nome_seguro(pedido.t_nome or pedido.titular_id.name)
        # OP (25/11): o "Editar contrato" aparece como antes (titular com contrato assinado), mas
        # leva à ficha da família ("O que a pessoa quer fazer?"); o pedido corrigível, "Corrigir"
        Editar = self.env["gz.recepcao.editar"]
        editar = "/recepcao/contratos/pedido/%d/corrigir" % pedido.id \
            if acao._gz_pode_corrigir(pedido)[0] \
            else Editar._gz_url(pedido.titular_vinculo_id, unidade) and Editar._gz_url_porta(
                pedido.titular_vinculo_id, unidade)
        return {
            "contexto": contexto, "nome": self._gz_nome(pedido), "numero": pedido.name or "",
            "pedido_id": pedido.id, "motivo": motivo,
            "roteiro": unidade._gz_rc_roteiro(contexto, nome,
                                              self._gz_convenio_nome(pedido.convenio_id),
                                              pedido.name),
            "reenviar": bool(acao._gz_tipo_reenvio(pedido)), "editar": editar,
            "tentativas": self._gz_tentativas(pedido),
        }

    # ── 2. Meu dia ─────────────────────────────────────────────────────
    @api.model
    def _gz_meu_dia(self, unidade, contadores=None, coop=None):
        """Os cartões do "Meu dia": só os que têm algo (lista vazia = nada a mostrar)."""
        Adesao = self.env["gz.clinica.adesao"]
        agora = fields.Datetime.now()
        contadores = contadores or self._gz_contadores(unidade)
        cartoes = []
        vencidos = Adesao.search_count(self._gz_dominio_aba(unidade, "conferir", "vencidos",
                                                            agora=agora))
        if vencidos:
            cartoes.append({"chave": "vencidos", "numero": vencidos,
                            "texto": "vencido" if vencidos == 1 else "vencidos",
                            "detalhe": "para conferir", "cor": "perigo",
                            "url": "/recepcao/contratos?aba=conferir&filtro=vencidos"})
        if contadores.get("ligar"):
            quantos = contadores["ligar"]
            cartoes.append({"chave": "ligar", "numero": quantos, "texto": "para ligar",
                            "detalhe": "", "cor": "atencao",
                            "url": "/recepcao/contratos?aba=ligar"})
        papel = self._gz_dom_aguardando_papel(unidade)
        if papel is not None:
            quantos = Adesao.search_count(Domain("company_id", "=", unidade.id) & papel)
            if quantos:
                cartoes.append({"chave": "papel", "numero": quantos,
                                "texto": "aguardando papel assinado", "detalhe": "",
                                "cor": "info",
                                "url": "/recepcao/contratos?aba=esperando&filtro=papel"})
        coop = coop if coop is not None else self._gz_coop_resumo(unidade)
        hoje = unidade._gz_hoje()
        for convenio in self._gz_convenios(unidade):
            if (convenio.gz_rc_dia_envio or "4") != str(hoje.weekday()):
                continue
            a_enviar = coop["a_enviar_por_convenio"].get(convenio.id, 0)
            if not a_enviar:
                continue
            cartoes.append({"chave": "envio", "numero": "",
                            "texto": "Hoje é dia de enviar o pacote à %s" % (convenio.name or ""),
                            "detalhe": "%d contrato%s a enviar" % (a_enviar,
                                                                   "" if a_enviar == 1 else "s"),
                            # FR11: leva ao Relatório de inclusão (onde se exporta)
                            "cor": "envio", "botao": "Ir para o Relatório de inclusão",
                            "url": "/recepcao/contratos/relatorio"})
        return cartoes

    # ── 6. Auditoria (o ciclo com a cooperativa) ─────────────────────────────────────────────────
    @api.model
    def _gz_coop_inicio(self, unidade):
        hoje = unidade._gz_hoje()
        inicio = hoje - timedelta(days=COOP_JANELA_DIAS)
        desde = unidade.sudo().gz_rc_coop_desde
        return max(inicio, desde) if desde else inicio

    @api.model
    def _gz_coop_linhas(self, unidade):
        """As linhas da aba (as do Relatório de inclusão de cada convênio da unidade, da janela),
        com o estado do ciclo. Sem QR (a aba não é o relatório)."""
        Relatorio = self.env["gz.recepcao.relatorio"]
        Ciclo = self.env["gz.recepcao.cooperativa"].sudo()
        hoje = unidade._gz_hoje()
        inicio = self._gz_coop_inicio(unidade)
        convenios = self._gz_convenios(unidade)
        linhas = []
        for convenio in convenios:
            for grupo in Relatorio._gz_grupos(unidade, convenio, inicio, hoje):
                linhas.append((convenio, grupo))
        eventos = self.env["gz.clinica.vinculo.evento"].browse(
            [evento.id for _c, grupo in linhas for evento in grupo["eventos"]])
        ciclos = {ciclo.evento_id.id: ciclo for ciclo in Ciclo.search(
            [("evento_id", "in", eventos.ids)])} if eventos else {}
        saida = []
        varios = len(convenios) > 1
        for convenio, grupo in linhas:
            saida.append(self._gz_coop_linha(unidade, convenio, grupo, ciclos, varios))
        return saida

    @api.model
    def _gz_coop_estado(self, unidade, grupo, ciclos):
        """(estado, rótulo, enviado_em) de uma linha pelos ciclos dos eventos. FR11: o "Autorizado"
        saiu (o autorizado_em antigo, se houver, não conta)."""
        dos_eventos = [ciclos.get(evento.id) for evento in grupo["eventos"]]
        enviados = [c.enviado_em for c in dos_eventos if c and c.enviado_em]
        if dos_eventos and len(enviados) == len(dos_eventos):
            primeiro = pytz.utc.localize(min(enviados)).astimezone(unidade._gz_fuso())
            return "enviado", "Exportado em %s" % primeiro.strftime("%d/%m"), min(enviados)
        return "a_enviar", "A enviar", min(enviados) if enviados else False

    @api.model
    def _gz_coop_linha(self, unidade, convenio, grupo, ciclos, varios=False):
        Relatorio = self.env["gz.recepcao.relatorio"]
        titular = grupo["titular"]
        vinculo = Relatorio._gz_vinculo_titular(convenio, titular)
        estado, rotulo, _enviado = self._gz_coop_estado(unidade, grupo, ciclos)
        dependentes = [nome_seguro(evento.paciente_id.name or "") for evento in grupo["eventos"]
                       if evento.tipo == "inclusao"]
        return {
            "chave": "l%d" % min(evento.id for evento in grupo["eventos"]),
            "data": grupo["dia"].strftime("%d/%m/%Y"),
            "tipo": "Contrato novo" if grupo["tipo"] == "cadastro" else "Inclusão de dependente",
            "titular": nome_seguro(titular.name or ""),
            "uc": vinculo.numero_identificacao or "—",
            "dependentes": ", ".join(dependentes) or "—",
            "convenio": (convenio.name or "") if varios else "",
            "convenio_id": convenio.id,
            "estado": estado, "rotulo": rotulo,
            "eventos": [evento.id for evento in grupo["eventos"]],
        }

    @api.model
    def _gz_coop_resumo(self, unidade, linhas=None):
        linhas = self._gz_coop_linhas(unidade) if linhas is None else linhas
        por_convenio = {}
        for linha in linhas:
            if linha["estado"] == "a_enviar":
                por_convenio[linha["convenio_id"]] = por_convenio.get(linha["convenio_id"], 0) + 1
        return {"a_enviar": sum(por_convenio.values()),
                "a_enviar_por_convenio": por_convenio}


class GzRecepcaoRelatorioFR8(models.AbstractModel):
    _inherit = "gz.recepcao.relatorio"

    @api.model
    def _gz_marcar_enviado(self, unidade, contratos, exportacao=None):
        """O PONTO ÚNICO da marca "Enviado" (FR8; obra 0811, item 2: chamado SÓ pelo "Sim, enviei",
        `exportacao.py`), com os eventos do arquivo (`contratos`: as linhas de `_gz_linhas`, com
        "eventos", ou um recordset de `gz.clinica.vinculo.evento`). Só os eventos dos convênios da
        unidade. Com o arquivo (`exportacao`): marca o que ainda não tinha envio CONFIRMADO (o
        antigo, marcado pelo download, ganha a data e o arquivo de agora); sem ele, o que ainda não
        tinha marca nenhuma. Devolve quantos eventos foram marcados agora."""
        Evento = self.env["gz.clinica.vinculo.evento"]
        if isinstance(contratos, models.BaseModel):
            eventos = contratos
        else:
            eventos = Evento.browse([evento for linha in contratos or []
                                     for evento in linha.get("eventos") or []])
        convenios = self.env["gz.recepcao.consulta"]._gz_convenios(unidade)
        eventos = eventos.exists().filtered(lambda evento: evento.convenio_id in convenios)
        if not eventos:
            return 0
        ciclos = self.env["gz.recepcao.cooperativa"]._gz_garantir(unidade, eventos)
        if exportacao:
            novos = ciclos.filtered(lambda ciclo: not ciclo.exportacao_id)
        else:
            novos = ciclos.filtered(lambda ciclo: not ciclo.enviado_em)
        if novos:
            valores = {"enviado_em": fields.Datetime.now(), "enviado_por_id": self.env.user.id}
            if exportacao:
                valores["exportacao_id"] = exportacao.id
            novos.sudo().write(valores)
        return len(novos)

    @api.model
    def _gz_selo_enviado(self, unidade, eventos, termos=None):
        """ "já constou em relatório enviado em dd/mm" (Q-REL-7: no PDF, para a cooperativa ver o
        que se repete entre períodos que se sobrepõem) — só de envio CONFIRMADO ("Sim, enviei"):
        o ciclo do evento com o arquivo, ou o arquivo respondido "Sim" que levou o termo (sistema
        antigo). Senão, ""."""
        datas = []
        if eventos:
            datas += self.env["gz.recepcao.cooperativa"].sudo().search(
                [("evento_id", "in", eventos.ids), ("exportacao_id", "!=", False),
                 ("enviado_em", "!=", False)]).mapped("enviado_em")
        if termos:
            datas += self.env["gz.recepcao.exportacao"].sudo().search(
                [("termo_ids", "in", termos.ids), ("resposta", "=", "sim"),
                 ("empresa_id", "=", unidade.id)]).mapped("respondido_em")
        datas = [data for data in datas if data]
        if not datas:
            return ""
        local = pytz.utc.localize(min(datas)).astimezone(unidade._gz_fuso())
        return "já constou em relatório enviado em %s" % local.strftime("%d/%m")


class GzRecepcaoAcaoFR8(models.AbstractModel):
    _inherit = "gz.recepcao.acao"

    # ── 5. a retenção do cancelamento ──────────────────────────────────
    @api.model
    def _gz_telefone_de(self, ator, numero, pedido=None):
        """(texto, tel:) de `numero`, registrando que a recepcionista viu; ou False."""
        digitos = so_digitos(numero or "")
        if digitos.startswith("55") and len(digitos) in (12, 13):
            digitos = digitos[2:]
        if len(digitos) < 10:
            return False
        self.env["gz.recepcao.log"]._gz_registrar("viu_telefone", empresa=ator.unidade,
                                                  pedido=pedido or None)
        meio = 5 if len(digitos) == 11 else 4
        return {"texto": "(%s) %s-%s" % (digitos[:2], digitos[2:2 + meio], digitos[2 + meio:]),
                "tel": "+55" + digitos}

    @api.model
    def _gz_retencao(self, ator, registro, resultado, codigo):
        """O resultado da ligação de RETENÇÃO, sobre o pedido de cancelamento JÁ registrado (a data
        do pedido é a prova; conselho, 24/10). "Manteve o contrato" grava a reversão no registro
        (e encerra as tarefas do gestor com o aviso); os outros só registram a ligação."""
        from .consultas import RESULTADOS_RETENCAO
        rotulos = dict(RESULTADOS_RETENCAO)
        if resultado not in rotulos:
            return {"ok": False, "repetido": False, "erro": "Escolha como foi a ligação."}
        if not self.env["gz.recepcao.ato"]._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": "Recarregue a página e tente de novo."}
        try:
            return self._gz_retencao_fazer(ator, registro, resultado, codigo, rotulos)
        except UserError as erro:
            from .acoes import texto_do_erro
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}

    @api.model
    def _gz_retencao_fazer(self, ator, registro, resultado, codigo, rotulos):
        from odoo.addons.gz_clinica.models.gz_marcas import MARCA
        from .desistencia import MARCA_RETENCAO
        Ato = self.env["gz.recepcao.ato"]
        usuario = self.env.user
        pedido = registro.pedido_id
        with self.env.cr.savepoint():
            if not Ato._gz_marcar(codigo, "ligou", pedido or None):
                return {"ok": True, "repetido": True, "erro": ""}
            if resultado == "manteve":
                if registro.retencao_resultado:
                    raise UserError(self.env._("Este pedido já foi revertido."))
                registro.sudo().with_context(**{MARCA_RETENCAO: MARCA}).write({
                    "retencao_resultado": "manteve", "revertido_em": fields.Datetime.now(),
                    "revertido_por_id": usuario.id})
                texto = self.env._(
                    "Ligação de retenção registrada por %(u)s: o associado MANTEVE o contrato "
                    "(pedido %(n)s revertido). Não conclua o cancelamento.", u=usuario.name,
                    n=registro.name)
                for atividade in registro.sudo().activity_ids:
                    atividade.action_feedback(feedback=texto)
            elif resultado == "mantem_cancelamento":
                texto = self.env._(
                    "Ligação de retenção registrada por %(u)s: o associado mantém o cancelamento "
                    "(pedido %(n)s).", u=usuario.name, n=registro.name)
            else:
                texto = self.env._(
                    "Ligação de retenção registrada por %(u)s: %(r)s. Tentar de novo amanhã; o pedido "
                    "%(n)s já está registrado com a data em que o associado pediu.",
                    u=usuario.name, r=rotulos[resultado].lower(), n=registro.name)
            registro.sudo().message_post(body=texto, subtype_xmlid="mail.mt_note",
                                         author_id=usuario.partner_id.id)
            if registro.titular_id:
                registro.titular_id.sudo().with_context(gz_registro_clinico=True).message_post(
                    body=texto, subtype_xmlid="mail.mt_note", author_id=usuario.partner_id.id)
            if pedido:
                self._gz_nota(pedido, texto, comentario=True)
            self.env["gz.recepcao.log"]._gz_registrar(
                "ligou", empresa=ator.unidade, pedido=pedido or None,
                campo="retencao:%s" % resultado)
        return {"ok": True, "repetido": False, "erro": ""}
