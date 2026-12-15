# -*- coding: utf-8 -*-
"""FR14 (26/10/2026): **Exclusão ou cancelamento** — a recepção gera, imprime e conclui o termo de
EXCLUSÃO DE DEPENDENTE ou de CANCELAMENTO, sem o gestor (decisão do dono).

O fluxo (tudo pelo servidor; a página só manda o que a recepcionista digitou):

1. **Buscar pelo CPF do titular** (`_gz_buscar`): o titular ATIVO de um convênio DESTA unidade
   preenche tudo sozinho (nome, UC, plano, os dependentes para marcar; no cancelamento, os 7 dias e
   a multa). CPF de outra unidade: a frase de sempre, sem dado de lá. Dependente, convênio já
   encerrado ou pedido ainda em andamento: a frase do que fazer. **Sem cadastro** (o sistema
   antigo): o formulário curto — os dados digitados ficam SÓ no termo (decisão do dono, conselho
   de 26/10): nada de contato, vínculo, cobrança ou carteirinha (criar o vínculo registraria a
   adesão e cobraria a taxa).
2. **Salvar** (`_gz_salvar`): o termo nasce (o texto vigente do tipo) com os dados da saída
   gravados no termo pelo servidor (`gz_rc_saida_*`) e SEM envio automático. A multa é calculada
   UMA vez, aqui, na data do pedido, e congelada no termo: o titular assina o valor que vai ser
   cobrado. Dentro dos 7 dias da assinatura do contrato: sem multa.
3. **Imprimir** (`_gz_pdf`): o termo + a folha de assinatura à mão (com a linha do documento com
   foto conferido). **Assinatura eletrônica**: só com a chave global ligada (Definições ›
   Contratos; nasce DESLIGADA) e só para quem tem cadastro — o termo vai ao titular pelo gz_sign.
4. **Anexar o papel assinado** (`_gz_anexar`): o termo fica "assinado em papel" e o efeito roda:
   * exclusão: o caminho que já existia (R4, `gz_rc_exclusao_motivo`) desliga os dependentes;
   * cancelamento: `gz_cancelar_contrato` UMA vez, com a data do pedido e a multa que o titular
     assinou (ou isento nos 7 dias), sem um segundo termo (`gz_termos_desligados`). Contrato já
     inativo: não cancela de novo (e o `gz_clinica` recusa o segundo cancelamento — multa dupla);
   * sistema antigo: só a prova (o termo assinado).
   Depois, o LEMBRETE manual "avise a cooperativa" até "Já avisei" (R4c).

Quem pode: a recepção da unidade (a porta da área). O termo é da UNIDADE (`company_id`); a rota
confere o termo pela unidade e pela marca `gz_rc_saida` (404 neutro para o resto).

Obra 0811 (lote R-FAM):
* O9 (dono, 08/11 22:23) — revisto na obra 0512 (Q49/Q49a): o CPF de um DEPENDENTE na busca diz
  que, para tirar alguém, se digita o CPF do titular; o dependente ADULTO que quer sair por conta
  própria assina a PRÓPRIA saída no balcão — `sair_url`, a ação "Sair do convênio (assinado por
  ele)" da linha dele na ficha da família (`porta_unica.py`). Não vai mais ao gestor como
  "separacao";
* BUG-11 / G6: concluída a exclusão assinada pelo titular, quem saiu com 18 anos ou mais ganha o
  "Abrir um Contrato novo para {nome}" (`contrato_novo` na ficha do termo; o Contrato novo vem
  preenchido com nome, CPF e nascimento por `_gz_contrato_novo_de`, sem contato).
"""
import base64
import io
import logging
from datetime import date, timedelta

import pytz

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from odoo.addons.gz_clinica.models.familia_frases import texto_resultado
from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica.models.vinculo_cancelamento_familia import (
    CHAVE_DESMARCAR, EscolhasConsultas)
from odoo.addons.gz_clinica.models.vinculo_contrato import MARCA_ISENCAO
from odoo.addons.gz_clinica_adesao.models import arquivos_pedido
from odoo.addons.gz_clinica_adesao.models.adesao import cpf_valido, so_digitos
from odoo.addons.gz_clinica_adesao.models.cadastro import DOCS_MAX_BYTES
from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS
from odoo.addons.gz_clinica_adesao.models.higiene import primeiro_nome_seguro, sem_invisiveis
from odoo.addons.gz_clinica_adesao.models.lembretes_recepcao import fez_18_em
from odoo.addons.gz_contratos.models.contrato import GzDados

from .consultas import cpf_formatado
from .contrato_dependentes import TEXTO_OUTRA_UNIDADE
from .desistencia import CANAIS

_logger = logging.getLogger(__name__)

#: a chave GLOBAL (uma para as cinco empresas): a assinatura eletrônica destes termos
PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"
#: Obra 2811 (F4.3, ENG-8; dono: Q8): chave DORMENTE (desligada nas cinco) com data de decisão. Até
#: lá o dono decide: ligar, ou o ramo eletrônico sai em três tempos (esconder a chave, remover o
#: código, migração que apaga o parâmetro). Passada a data com a chave desligada, o teste de guarda
#: (`test_2811_s_d3`) fica vermelho para lembrar a decisão.
SAIDA_ELETRONICA_DECIDIR_ATE = date(2026, 12, 28)
TIPOS_SAIDA = [("exclusao", "Tirar dependente"), ("cancelamento", "Cancelar o contrato")]
MOTIVOS = {
    "exclusao": (("pedido_titular", "Pedido do titular"),
                 ("mudou", "Mudou de casa ou de cidade"),
                 ("outro", "Outro motivo")),
    "cancelamento": (("custo", "Achou caro"),
                     ("nao_usa", "Não usa o convênio"),
                     ("mudou", "Mudou de cidade"),
                     ("atendimento", "Insatisfeito com o atendimento"),
                     ("outro", "Outro motivo")),
}
XMLID_TIPO = {"exclusao": "gz_contratos_clinica.tipo_termo_exclusao",
              "cancelamento": "gz_contratos_clinica.tipo_termo_cancelamento"}
XMLID_TIPO_ANTIGO = {"exclusao": "gz_portal_recepcao.tipo_termo_exclusao_antigo",
                     "cancelamento": "gz_portal_recepcao.tipo_termo_cancelamento_antigo"}
#: os campos do termo que só o servidor grava (a saída pela Gestão de Contratos)
CAMPOS_DA_SAIDA = ("gz_rc_saida", "gz_rc_saida_motivo", "gz_rc_saida_pedido_em",
                   "gz_rc_saida_isenta", "gz_rc_saida_multa", "gz_rc_saida_meses",
                   "gz_rc_saida_antigo", "gz_rc_saida_por_id", "gz_rc_saida_coop_em",
                   "gz_rc_saida_coop_por_id", "gz_rc_saida_resultado", "gz_rc_coop_voltou",
                   "gz_rc_saida_multa_estado", "gz_rc_saida_multa_por_id",
                   "gz_rc_saida_multa_em", "gz_rc_saida_declarado_em",
                   "gz_rc_saida_declarado_canal", "gz_rc_saida_sem_confirmar_em",
                   "gz_rc_saida_print", "gz_rc_saida_print_nome", "gz_rc_saida_desmarcar",
                   # C9 (O2E): o termo nasceu do pedido do titular no portal (`portal_exclusao.py`)
                   "gz_rc_saida_portal")
#: V4 (conselho V3, OPS-1; dono 09/11 19:04): o cancelamento com multa a cobrar (fora dos 7 dias,
#: plano que cobra — "Saída antes do prazo" no plano comercial, que nasce "Sem multa") entra na
#: conferência do gestor ANTES de a multa ser faturada; sem multa, segue como sempre
MULTA_ESTADOS = [("a_conferir", "A conferir pelo gestor"), ("faturada", "Faturada"),
                 ("dispensada", "Não cobrada (gestor)"),
                 ("data_confirmada", "Data do pedido confirmada: sem multa (gestor)")]
#: SEG-2 (dono, 24/11 15:34): como o termo diz o canal do pedido declarado ("…, pelo telefone, …")
CANAL_NO_TEXTO = {"balcao": "no balcão", "telefone": "pelo telefone",
                  "whatsapp": "pelo WhatsApp", "outro": "por outro meio (e-mail, carta)"}
ESTADOS_A_ASSINAR = ("rascunho", "gerado", "em_assinatura")
SAIDAS_POR_HORA = 30
DEPENDENTES_MAX = 10
NOME_MAX = 120
#: o pedido de cancelamento registrado ("O associado quer cancelar?") vale como data do pedido
#: até este tanto de dias (depois, a data é a do termo)
DIAS_DO_REGISTRO = 30
#: a exclusão sem ninguém marcado (o FR14 e o motor)
TEXTO_MARQUE_QUEM_SAI = "Marque quem sai do contrato."
TEXTO_TETO = "Muitas tentativas nesta hora. Espere um pouco e tente de novo."
#: O9 (dono, 08/11 22:23; revisto na obra 0512, Q49): o CPF de um dependente na busca da saída
#: a chave do erro "dependente pediu a saída" no retorno de `_gz_buscar` (O9; o L4 testa esta)
ERRO_SO_O_TITULAR = "so_o_titular"
TEXTO_SO_O_TITULAR = ("Este CPF é de um dependente. Para tirar alguém da família, digite o CPF do "
                      "titular.")
#: Q49: o dependente adulto assina a própria saída, na ficha da família
TEXTO_SAIR_PELO_PROPRIO = ("Se %s quer sair por conta própria, use \"Sair do convênio (assinado "
                           "por ele)\" na ficha da família: ele mesmo assina, aqui.")


def _limpo(texto, limite=NOME_MAX):
    texto = sem_invisiveis(texto if isinstance(texto, str) else "")
    return " ".join(texto.split())[:limite]


def _moeda(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


class GzContratoSaida(models.Model):
    _inherit = "gz.contrato"

    gz_rc_saida = fields.Selection(
        TIPOS_SAIDA, "Saída pela Gestão de Contratos", readonly=True, copy=False, index=True,
        help="Termo de exclusão ou de cancelamento gerado pela recepção na Gestão de Contratos "
             "(\"Alterar dependentes ou editar contrato\"): assinado, o sistema conclui a saída sozinho.")
    gz_rc_saida_motivo = fields.Char("Motivo da saída", readonly=True, copy=False)
    gz_rc_saida_pedido_em = fields.Datetime(
        "Pedido da saída em", readonly=True, copy=False,
        help="Quando o titular pediu (o registro do pedido de cancelamento, se houver; senão, quando "
             "o termo foi gerado). É a data que vale para os 7 dias, a multa e o fim da cobrança.")
    gz_rc_saida_isenta = fields.Boolean(
        "Sem multa (dentro dos 7 dias)", readonly=True, copy=False)
    gz_rc_saida_multa = fields.Float("Multa no termo", readonly=True, copy=False,
                                     help="A multa calculada ao gerar o termo — a que o titular "
                                          "assina e a que é cobrada.")
    gz_rc_saida_meses = fields.Integer("Meses restantes no termo", readonly=True, copy=False)
    gz_rc_saida_antigo = fields.Json(
        "Dados do sistema antigo", readonly=True, copy=False,
        help="Titular sem cadastro no Odoo (sistema antigo): os dados digitados pela recepção, só "
             "neste termo.")
    gz_rc_saida_por_id = fields.Many2one("res.users", "Termo gerado por", readonly=True,
                                         copy=False)
    gz_rc_saida_coop_em = fields.Datetime("Cooperativa avisada em", readonly=True, copy=False)
    gz_rc_saida_coop_por_id = fields.Many2one("res.users", "Cooperativa avisada por",
                                              readonly=True, copy=False)
    gz_rc_saida_resultado = fields.Char("O que a saída fez", readonly=True, copy=False)
    # V4 (conselho V3, BUG-01): a saída desfeita (`gz_desfazer_saida`) DEPOIS do aviso à
    # cooperativa reabre o lembrete deste termo com "X voltou à UC Y (saída desfeita)"
    gz_rc_coop_voltou = fields.Char(
        "Voltou (saída desfeita)", readonly=True, copy=False,
        help="Quem voltou à família depois de a exclusão já ter sido avisada à cooperativa: o "
             "lembrete pede à recepção que avise a volta (o aviso é manual).")
    # V4 (conselho V3, OPS-1): a multa do cancelamento passa pelo gestor antes de ser faturada
    gz_rc_saida_multa_estado = fields.Selection(
        MULTA_ESTADOS, "Multa (conferência do gestor)", readonly=True, copy=False, index=True,
        help="O cancelamento com multa feito pela recepção: o convênio já foi cancelado; a multa "
             "só é faturada depois que o gestor confere o termo.")
    gz_rc_saida_multa_por_id = fields.Many2one("res.users", "Multa conferida por", readonly=True,
                                               copy=False)
    gz_rc_saida_multa_em = fields.Datetime("Multa conferida em", readonly=True, copy=False)
    # SEG-2 (obra 2011, onda 1, tarefa D; D7; dono 24/11 15:34): o pedido registrado com data PARA
    # TRÁS que deixa a saída dentro dos 7 dias (sem multa), quando na hora de gerar o termo ela já
    # tem multa. A data é DECLARADA: o termo traz as duas situações por escrito (confirmada, sem
    # multa; não confirmada, a multa de R$ X), o convênio cancela na assinatura e a multa espera a
    # decisão do gestor (V4: "Data confirmada — sem multa" / "Não confirmada — cobrar a multa").
    # A data do pedido (`gz_rc_saida_pedido_em`) continua sendo a declarada.
    gz_rc_saida_declarado_em = fields.Datetime(
        "Pedido declarado em (a confirmar)", readonly=True, copy=False,
        help="A data do pedido registrado, anterior à geração do termo, que deixa a saída dentro "
             "dos 7 dias (sem multa). É declarada pela recepção: o gestor confirma (sem multa, com "
             "efeito nesta data) ou não (vale a multa do termo).")
    gz_rc_saida_declarado_canal = fields.Selection(
        CANAIS, "Canal do pedido declarado", readonly=True, copy=False)
    gz_rc_saida_sem_confirmar_em = fields.Datetime(
        "Saída se a data não se confirmar", readonly=True, copy=False,
        help="Quando o termo foi gerado: a data que vale para a saída e para a multa se o gestor "
             "não confirmar a data declarada.")
    gz_rc_saida_print = fields.Binary(
        "Print do pedido (WhatsApp)", attachment=True, readonly=True, copy=False,
        help="O print da mensagem em que o associado pediu o cancelamento, anexado pela recepção "
             "junto com o termo assinado: o gestor confere a data por ele.")
    gz_rc_saida_print_nome = fields.Char("Nome do print", readonly=True, copy=False)
    # D3 (O2A): as consultas marcadas que a família pediu para DESMARCAR no cancelamento (ids); as
    # outras ficam como particular (o padrão). Escolhidas ao gerar o termo, valem na assinatura.
    gz_rc_saida_desmarcar = fields.Json(
        "Consultas a desmarcar", readonly=True, copy=False,
        help="As consultas marcadas de quem perde o convênio que a família pediu para desmarcar. "
             "As outras continuam marcadas, como particulares.")

    # ── só o servidor grava ────────────────────────────────────────────
    def _gz_rc_saida_so_do_servidor(self, vals_list):
        if not self.env.su and any(set(CAMPOS_DA_SAIDA) & set(vals) for vals in vals_list):
            raise UserError(_("A saída pela Gestão de Contratos é gravada só pelo sistema."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_rc_saida_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_rc_saida_so_do_servidor([vals])
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c not in CAMPOS_DA_SAIDA])

    # ── os dados do texto (sistema antigo; a multa congelada) ──────────
    def _gz_dados(self):
        dados = super()._gz_dados()
        termo = self.sudo()
        if termo.gz_rc_saida_antigo:
            dados["antigo"] = GzDados("antigo", dict(termo.gz_rc_saida_antigo))
        if termo.gz_rc_saida == "exclusao" and not termo.gz_rc_saida_antigo \
                and termo._gz_motor_multa_do_termo() is None:
            # REAUD-1 (C3): o "Tirar dependente" (o titular assina) leva a multa de quem sai, pela
            # regra única do núcleo (`gz_contratos_clinica`, `_gz_motor_multa_do_termo`); a saída
            # assinada pelo PRÓPRIO dependente (Q49/Q56) não tem multa
            dados["multa"] = GzDados("multa", {"valor": _moeda(0.0), "meses_restantes": 0})
        if termo.gz_rc_saida == "cancelamento" and not termo.gz_rc_saida_antigo:
            # O titular assina o valor que vai ser cobrado: o calculado ao gerar o termo.
            dados["multa"] = GzDados("multa", {
                "valor": _moeda(0.0 if termo.gz_rc_saida_isenta else termo.gz_rc_saida_multa),
                "meses_restantes": 0 if termo.gz_rc_saida_isenta else termo.gz_rc_saida_meses})
        return dados

    def _gz_renderizar(self, html):
        """SEG-2 (dono, 24/11 15:34): o termo de cancelamento com a data do pedido DECLARADA traz as
        duas situações por escrito, no fim do texto (o texto do modelo não muda; os anexos, também
        renderizados aqui, não levam o bloco)."""
        corpo = super()._gz_renderizar(html)
        termo = self.sudo()
        if termo.gz_rc_saida == "cancelamento" and termo.gz_rc_saida_declarado_em and html \
                and termo.versao_id and html == termo.versao_id.corpo:
            corpo = Markup(corpo) + termo._gz_rc_declarado_bloco()
        return corpo

    def _gz_rc_declarado_bloco(self):
        """O parágrafo das duas situações (HTML, valores escapados)."""
        self.ensure_one()
        termo = self.sudo()
        return Markup('<p class="gz-pedido-declarado"><strong>%s</strong> %s</p>') % (
            _("Data do pedido a confirmar."), termo._gz_rc_declarado_texto())

    def _gz_rc_declarado_texto(self):
        """"Pedido de cancelamento declarado em dd/mm/aaaa às hh:mm, pelo <canal>, a confirmar pela
        Convsul. Confirmada a data, a saída é sem multa. Não confirmada, vale a multa de R$ X,
        conforme a cláusula de permanência." (vazio sem a data declarada)."""
        self.ensure_one()
        termo = self.sudo()
        if not termo.gz_rc_saida_declarado_em:
            return ""
        return _("Pedido de cancelamento declarado em %(q)s, %(c)s, a confirmar pela Convsul. "
                 "Confirmada a data, a saída é sem multa. Não confirmada, vale a multa de R$ %(v)s, "
                 "conforme a cláusula de permanência.") % {
            "q": self.env["gz.recepcao.saida"]._gz_local(termo.company_id,
                                                         termo.gz_rc_saida_declarado_em),
            "c": CANAL_NO_TEXTO.get(termo.gz_rc_saida_declarado_canal or "", _("por canal não "
                                                                              "informado")),
            "v": _moeda(termo.gz_rc_saida_multa)}

    # ── o efeito, ao assinar ───────────────────────────────────────────
    def _gz_rc_saida_data(self, momento=None):
        """A data do pedido, no dia da unidade (o que conta a multa e os 7 dias). `momento`: outra
        hora do termo (SEG-2: a da geração, que vale se a data declarada não se confirmar)."""
        self.ensure_one()
        termo = self.sudo()
        fuso = pytz.timezone(termo.company_id.partner_id.tz or "America/Sao_Paulo")
        momento = momento or termo.gz_rc_saida_pedido_em or fields.Datetime.now()
        return pytz.utc.localize(momento).astimezone(fuso).date()

    def _gz_rc_saida_conferir_cancelamento(self):
        """Antes de valer: o contrato ainda está ativo e a multa é a que o titular assinou."""
        self.ensure_one()
        termo = self.sudo()
        vinculo = termo.vinculo_id
        if not vinculo.ativo:
            raise UserError(_("O convênio de %s já está encerrado: este termo não cancela nada. "
                              "Descarte o termo.") % (vinculo.paciente_id.name or ""))
        if termo.gz_rc_saida_isenta:
            return
        # SEG-2: com a data declarada, a multa do termo é a da geração (a que vale se o gestor não
        # confirmar a data); confere-se por ela
        valor, _meses = vinculo.gz_calcular_multa(
            termo._gz_rc_saida_data(termo.gz_rc_saida_sem_confirmar_em))
        if round(valor or 0.0, 2) != round(termo.gz_rc_saida_multa or 0.0, 2):
            raise UserError(_(
                "A multa mudou desde que o termo foi gerado (R$ %(a)s no termo, R$ %(b)s hoje). "
                "Descarte este termo e gere um novo.") % {
                "a": _moeda(termo.gz_rc_saida_multa), "b": _moeda(valor)})

    def _gz_validar_efeito_cancelamento(self):
        if self.sudo().gz_rc_saida == "cancelamento":
            self._gz_rc_saida_conferir_cancelamento()
        parent = getattr(super(), "_gz_validar_efeito_cancelamento", None)
        return parent() if parent else None

    def _gz_efeito_cancelamento(self):
        termo = self.sudo()
        if termo.gz_rc_saida == "cancelamento" and not termo.gz_rc_saida_antigo:
            vinculo = termo.vinculo_id
            if not vinculo.ativo:
                # Já encerrado por outro caminho: nada de cancelar (e cobrar) de novo.
                termo.write({"gz_rc_saida_resultado": _("O convênio já estava encerrado: nada foi "
                                                        "cobrado de novo.")})
            else:
                termo._gz_rc_saida_conferir_cancelamento()
                # V4 (OPS-1): há multa a cobrar → o convênio cancela agora e a multa espera a
                # conferência do gestor (`action_gz_rc_multa_faturar`)
                conferir = termo._gz_rc_multa_a_conferir()
                motivo = _("Termo de cancelamento %(t)s assinado pelo titular%(p)s (%(m)s)") % {
                    "t": termo.name, "p": termo._gz_em_papel(),
                    "m": termo.gz_rc_saida_motivo or _("pedido do titular")}
                if conferir:
                    motivo += _(" — multa de R$ %s a conferir pelo gestor antes de ser "
                                "cobrada") % _moeda(termo.gz_rc_saida_multa)
                    motivo += termo._gz_rc_declarado_frase()
                # UMA vez, pelo caminho do gz_clinica (multa, cascata da família, evento), sem um
                # segundo termo de cancelamento (este é o termo). C4 (D7): "sem multa" aqui é o
                # que ESTE servidor conferiu — os 7 dias pela data provada (a geração do termo ou o
                # registro de até 1 h antes, `_gz_multa`) ou a multa que espera o gestor (V4) —, e
                # vai com a marca do servidor (`MARCA_ISENCAO`): a recepção não isenta sozinha.
                # D3 (O2A): as consultas que a família pediu para desmarcar (escolhidas ao gerar o
                # termo); a cascata desmarca só as que ela mesma acha
                desmarcar = EscolhasConsultas(
                    i for i in (termo.gz_rc_saida_desmarcar or []) if isinstance(i, int))
                # E5 (decisão R3 do coordenador): o cancelamento passa pelo MOTOR (`cancelar`, com
                # o `Ator` do termo: a trava, a regra do núcleo, a chave do termo); os dados da
                # ação são os deste termo (`_gz_motor_dados_do_termo`)
                resultados = termo.with_context(
                    gz_termos_desligados=MARCA, gz_rc_motivo_cancelamento=motivo,
                    **{MARCA_ISENCAO: MARCA, CHAVE_DESMARCAR: desmarcar}
                )._gz_motor_efeito_do_termo()
                eventos = self.env["gz.clinica.vinculo.evento"].sudo().browse(
                    [i for r in resultados for i in r["evento_ids"]])
                multa = sum(eventos.filtered(lambda e: e.tipo == "multa").mapped("valor"))
                # o que perdeu o sentido (adesão ou inclusão ainda sem assinatura da família): o
                # mesmo que o cancelamento pelo Odoo faz, calado aqui pela marca de cima
                (vinculo | vinculo.with_context(active_test=False).search(
                    [("titular_id", "=", vinculo.paciente_id.id),
                     ("convenio_id", "=", vinculo.convenio_id.id)]))._gz_termo_cancelar_pendentes()
                if conferir:
                    termo.write({"gz_rc_saida_multa_estado": "a_conferir",
                                 "gz_rc_saida_resultado": _(
                                     "Convênio cancelado. A multa de R$ %s vai para a conferência "
                                     "do gestor antes de ser cobrada.") % _moeda(
                                     termo.gz_rc_saida_multa) + termo._gz_rc_declarado_frase()})
                    termo._gz_rc_multa_avisar_gestor()
                else:
                    termo.write({"gz_rc_saida_resultado": (
                        _("Convênio cancelado. Multa cobrada: R$ %s.") % _moeda(multa) if multa
                        else _("Convênio cancelado, sem multa."))})
                termo._gz_rc_saida_concluir_pedidos()
        return super()._gz_efeito_cancelamento()

    # ── E5: o termo de cancelamento diz ao motor o que faz ─────────────
    def _gz_motor_acao_do_termo(self):
        """O termo de cancelamento da área (com cadastro no sistema novo) cancela pelo motor."""
        termo = self.sudo()
        if not termo.gz_motor_acao and termo.gz_rc_saida == "cancelamento" \
                and not termo.gz_rc_saida_antigo and termo.efeito == "cancelamento":
            return "cancelar"
        return super()._gz_motor_acao_do_termo()

    def _gz_motor_dados_do_termo(self, acao):
        """Os dados do `cancelar`: o motivo do histórico (o que o efeito montou), a data do pedido
        (a que conta a multa e os 7 dias) e a isenção que o SERVIDOR conferiu (os 7 dias ou a multa
        que espera o gestor, V4)."""
        if acao != "cancelar":
            return super()._gz_motor_dados_do_termo(acao)
        termo = self.sudo()
        return {"motivo": self.env.context.get("gz_rc_motivo_cancelamento") or termo.name,
                "data": termo._gz_rc_saida_data(),
                "isentar": bool(termo.gz_rc_saida_isenta or termo._gz_rc_multa_a_conferir())}

    # ── V4 (OPS-1): a multa do cancelamento passa pelo gestor ──────────
    def _gz_rc_multa_a_conferir(self):
        """Há multa a cobrar neste termo de cancelamento (fora dos 7 dias, valor > 0)?"""
        self.ensure_one()
        termo = self.sudo()
        return termo.gz_rc_saida == "cancelamento" and not termo.gz_rc_saida_antigo \
            and not termo.gz_rc_saida_isenta and round(termo.gz_rc_saida_multa or 0.0, 2) > 0

    def _gz_rc_declarado_frase(self):
        """SEG-2: a frase do pedido declarado com data anterior, para o motivo, o resultado e a
        tarefa do gestor (vazia sem ele)."""
        self.ensure_one()
        termo = self.sudo()
        if not termo.gz_rc_saida_declarado_em:
            return ""
        frase = " " + termo._gz_rc_declarado_texto() + " " + _(
            "Decida no termo: \"Data confirmada — sem multa\" ou \"Não confirmada — cobrar a "
            "multa\".")
        if termo.gz_rc_saida_print:
            frase += " " + _("O print do pedido está anexado ao termo.")
        return frase

    def _gz_rc_multa_avisar_gestor(self):
        """A tarefa "Conferir a multa" no termo, para os responsáveis da unidade (sem nenhum, o
        administrador — `_gz_adesao_responsaveis`)."""
        self.ensure_one()
        termo = self.sudo()
        nota = _("A recepção concluiu o cancelamento do termo %(t)s (o convênio já foi "
                 "cancelado). A multa de R$ %(v)s só é faturada depois da sua conferência: abra o "
                 "termo, confira o papel assinado e use \"Conferi: faturar a multa\" ou \"Não "
                 "cobrar a multa\".") % {"t": termo.name, "v": _moeda(termo.gz_rc_saida_multa)}
        nota += termo._gz_rc_declarado_frase()
        for responsavel in termo.company_id._gz_adesao_responsaveis():
            termo.activity_schedule(
                TIPO_GESTOR, user_id=responsavel.id, note=nota,
                summary=_("Conferir a multa do cancelamento %s") % termo.name)
        termo.message_post(body=nota, subtype_xmlid="mail.mt_note",
                           author_id=self.env.ref("base.partner_root").id)

    def action_gz_rc_multa_faturar(self):
        """O gestor conferiu: a multa congelada no termo é faturada (o mesmo caminho do
        `gz_clinica`: fatura em rascunho e o evento "multa")."""
        return self._gz_rc_multa_decidir(cobrar=True)

    def action_gz_rc_multa_dispensar(self):
        """O gestor decidiu não cobrar a multa (o convênio continua cancelado)."""
        return self._gz_rc_multa_decidir(cobrar=False)

    def action_gz_rc_data_confirmada(self):
        """SEG-2 (dono, 24/11 15:34): o gestor CONFIRMOU a data declarada do pedido — a saída é
        sem multa, com efeito na data declarada (nada é faturado)."""
        return self._gz_rc_multa_decidir(cobrar=False, data_declarada=True)

    def action_gz_rc_data_nao_confirmada(self):
        """SEG-2: o gestor NÃO confirmou a data declarada — vale a multa do termo (a da geração),
        faturada pelo caminho de sempre."""
        return self._gz_rc_multa_decidir(cobrar=True, data_declarada=True)

    def _gz_rc_multa_decidir(self, cobrar, data_declarada=False):
        if not (self.env.user.has_group("gz_clinica.group_gestor")
                or self.env.user.has_group("base.group_system")):
            raise AccessError(_("A conferência da multa é do gestor da unidade ou do "
                                "administrador."))
        self.check_access("read")
        for termo in self.sudo():
            # a mesma conferência em duas abas: a segunda espera e encontra "já conferida"
            self.env.cr.execute("SELECT id FROM gz_contrato WHERE id = %s FOR UPDATE",
                                (termo.id,))
            termo.invalidate_recordset(["gz_rc_saida_multa_estado"])
            if termo.gz_rc_saida_multa_estado != "a_conferir":
                raise UserError(_("A multa do termo %s já foi conferida.") % termo.name)
            if data_declarada and not termo.gz_rc_saida_declarado_em:
                raise UserError(_("O termo %s não tem data de pedido declarada a confirmar.")
                                % termo.name)
            vinculo = termo.vinculo_id
            valor = termo.gz_rc_saida_multa
            quem = self.env.user.name
            unidade = termo.company_id
            Saida = self.env["gz.recepcao.saida"]
            if data_declarada and not cobrar:
                efeito = termo._gz_rc_saida_data()
                resultado = _("Convênio cancelado. Data do pedido declarada (%(q)s) confirmada por "
                              "%(g)s: saída sem multa, com efeito em %(e)s.") % {
                    "q": Saida._gz_local(unidade, termo.gz_rc_saida_declarado_em), "g": quem,
                    "e": efeito.strftime("%d/%m/%Y")}
            elif cobrar:
                restantes = termo.gz_rc_saida_meses or 0
                fatura = vinculo._gz_faturar(valor, _("Multa por saída antecipada — %s mês(es) "
                                                      "restante(s)") % restantes)
                vinculo._gz_evento("multa", valor=valor, fatura=fatura,
                                   motivo=_("%(m)s mês(es) restante(s) — conferida por %(q)s") % {
                                       "m": restantes, "q": quem})
                resultado = _("Convênio cancelado. Multa cobrada: R$ %(v)s (conferida por "
                              "%(q)s).") % {"v": _moeda(valor), "q": quem}
                if data_declarada:
                    resultado += " " + _("Data do pedido declarada (%(q)s) não confirmada: vale a "
                                         "saída em %(e)s.") % {
                        "q": Saida._gz_local(unidade, termo.gz_rc_saida_declarado_em),
                        "e": termo._gz_rc_saida_data(
                            termo.gz_rc_saida_sem_confirmar_em).strftime("%d/%m/%Y")}
            else:
                resultado = _("Convênio cancelado. Multa de R$ %(v)s não cobrada (decisão de "
                              "%(q)s).") % {"v": _moeda(valor), "q": quem}
            estado = "faturada" if cobrar else (
                "data_confirmada" if data_declarada else "dispensada")
            termo.write({"gz_rc_saida_multa_estado": estado,
                         "gz_rc_saida_multa_por_id": self.env.uid,
                         "gz_rc_saida_multa_em": fields.Datetime.now(),
                         "gz_rc_saida_resultado": resultado})
            termo.message_post(body=resultado, subtype_xmlid="mail.mt_note",
                               author_id=self.env.user.partner_id.id)
            atividades = termo.activity_ids.filtered(
                lambda a: (a.summary or "").startswith(_("Conferir a multa")))
            if atividades:
                atividades.action_feedback(feedback=resultado)
        return True

    def _gz_efeito_exclusao(self):
        termo = self.sudo()
        saem = termo.dependente_vinculo_ids.filtered("ativo") \
            if termo.gz_rc_saida == "exclusao" else termo.dependente_vinculo_ids.browse()
        resultado = super()._gz_efeito_exclusao()
        if termo.gz_rc_saida == "exclusao" and termo.gz_rc_exclusao_motivo:
            # só quem ESTE termo tirou (quem já tinha saído não conta)
            saiu = saem.filtered(lambda v: not v.ativo)
            termo.write({"gz_rc_saida_resultado": _("Dependente(s) excluído(s): %s.") % (
                ", ".join(p.name for p in saiu.paciente_id if p.name) or "-")})
            termo._gz_rc_saida_concluir_pedidos()
        return resultado

    def _gz_rc_saida_concluir_pedidos(self):
        """Feita a saída pela recepção, a tarefa do pedido de cancelamento registrado ("O
        associado quer cancelar?") deste contrato está concluída (o registro em si não muda: é a
        prova da data)."""
        self.ensure_one()
        termo = self.sudo()
        if not termo.vinculo_id or termo.gz_rc_saida != "cancelamento":
            return
        registros = self.env["gz.recepcao.desistencia"].sudo().search(
            [("vinculo_id", "=", termo.vinculo_id.id), ("retencao_resultado", "=", False)])
        if registros.activity_ids:
            registros.activity_ids.action_feedback(feedback=_(
                "Concluído pela recepção: termo %s assinado.") % termo.name)

    # ── o que a área mostra ────────────────────────────────────────────
    def _gz_rc_saida_titular(self):
        """(nome, CPF em dígitos) do titular do termo."""
        self.ensure_one()
        termo = self.sudo()
        if termo.gz_rc_saida_antigo:
            return termo.gz_rc_saida_antigo.get("titular_nome", ""), \
                so_digitos(termo.gz_rc_saida_antigo.get("titular_cpf", ""))
        pessoa = termo.vinculo_id.paciente_id
        return pessoa.name or "", so_digitos(pessoa.vat or "")

    def _gz_rc_saida_assinante(self):
        """(rótulo, nome, CPF em dígitos, assina_o_dependente) de quem assina este termo no papel:
        o TITULAR. A saída assinada pelo próprio dependente (Q49/Q56, `porta_unica.py`) troca. O
        que a pessoa declara está no TEXTO do termo (uma fonte só, Q54); a folha não o repete."""
        self.ensure_one()
        nome, cpf = self._gz_rc_saida_titular()
        return _("Titular"), nome, cpf, False

    def _gz_rc_saida_uc(self):
        self.ensure_one()
        termo = self.sudo()
        if termo.gz_rc_saida_antigo:
            return termo.gz_rc_saida_antigo.get("uc", "")
        return termo.vinculo_id.uc_id.numero or termo.vinculo_id.numero_identificacao or ""

    def _gz_rc_saida_lembrete(self):
        """O texto do lembrete "avise a cooperativa" deste termo assinado."""
        self.ensure_one()
        termo = self.sudo()
        uc = self._gz_rc_saida_uc() or "-"
        if termo.gz_rc_saida == "cancelamento":
            return _("cancelamento da UC %s") % uc
        if termo.gz_rc_coop_voltou:
            # V4 (BUG-01): a saída foi desfeita depois do aviso — a recepção avisa a volta
            return _("%(n)s voltou à UC %(uc)s (saída desfeita)") % {
                "n": termo.gz_rc_coop_voltou, "uc": uc}
        if termo.gz_rc_saida_antigo:
            nomes = termo.gz_rc_saida_antigo.get("pessoas", "")
        else:
            pessoas = termo.dependente_vinculo_ids
            if termo.estado == "assinado":
                # V4 (BUG-01): quem voltou (saída desfeita antes do aviso) não entra no aviso
                pessoas = pessoas.filtered(lambda v: not v.ativo) or pessoas
            nomes = ", ".join(p.name for p in pessoas.paciente_id if p.name)
        return _("exclusão de %(n)s da UC %(uc)s") % {"n": nomes or "-", "uc": uc}


class PacienteConvenioSaidaAberta(models.Model):
    """O2A (C7/BUG-04): o titular saiu (por qualquer caminho) → o termo de saída da Gestão de
    Contratos ainda por assinar desta família (a EXCLUSÃO de dependente, que vale na assinatura, ou
    outro termo de cancelamento) é encerrado: "Cancelado", com a nota do motivo. Antes ficava na
    lista "Esperando o papel assinado"; assinado depois, tirava gente de um contrato que já não
    existia (ou de um novo, numa readesão)."""
    _inherit = "gz.clinica.paciente.convenio"

    @api.private
    def _gz_saidas_abertas_da_familia(self):
        self.ensure_one()
        return self.env["gz.contrato"].sudo().search([
            ("vinculo_id", "=", self.id), ("gz_rc_saida", "!=", False),
            ("estado", "in", ESTADOS_A_ASSINAR)], order="id")

    @api.private
    def _gz_abertos_da_familia(self):
        frases = super()._gz_abertos_da_familia()
        rotulos = dict(TIPOS_SAIDA)
        for termo in self._gz_saidas_abertas_da_familia():
            frases.append(_("termo %(n)s (%(t)s, esperando a assinatura)") % {
                "n": termo.name or "", "t": rotulos.get(termo.gz_rc_saida, "")})
        return frases

    @api.private
    def _gz_encerrar_abertos_da_familia(self, motivo, vinculos=None):
        frases = super()._gz_encerrar_abertos_da_familia(motivo, vinculos=vinculos)
        for termo in self._gz_saidas_abertas_da_familia():
            if vinculos is not None and not (termo.dependente_vinculo_ids & vinculos):
                continue        # R2 (E5): só o termo de saída de quem mudou de família
            try:
                with self.env.cr.savepoint():
                    termo.envio_pendente = False
                    termo.action_cancelar()
                    termo.write({"gz_rc_saida_resultado": _("Encerrado sem efeito: %s.")
                                 % motivo})
                    termo.message_post(body=_("Encerrado: %s.") % motivo,
                                       subtype_xmlid="mail.mt_note")
                frases.append(_("termo %s (Gestão de Contratos) cancelado") % (termo.name or ""))
            except Exception as erro:  # noqa: BLE001 — o cancelamento do contrato não para aqui
                _logger.info("GZ saída: termo %s não cancelado no cancelamento: %s",
                             termo.name, erro)
                frases.append(_("termo %(n)s NÃO cancelado (%(e)s): descarte à mão") % {
                    "n": termo.name or "", "e": erro})
        return frases


class ResConfigSettingsSaida(models.TransientModel):
    _inherit = "res.config.settings"

    gz_rc_saida_eletronica = fields.Boolean(
        "Assinatura eletrônica nos termos de exclusão e cancelamento",
        config_parameter=PARAMETRO_ELETRONICA,
        help="Vale para as cinco empresas. Desligada (o padrão): o termo de exclusão ou de "
             "cancelamento gerado pela Gestão de Contratos é só impresso e assinado em papel, na "
             "unidade. Ligada: a recepção pode também enviar o termo ao titular para assinar no "
             "celular (só quem tem cadastro).")

    def set_values(self):
        antes = self.env["gz.recepcao.saida"]._gz_eletronica()
        super().set_values()
        depois = self.env["gz.recepcao.saida"]._gz_eletronica()
        if antes != depois:
            # Quem mudou, quando e para qual valor (o `set_param` não deixa rastro).
            self.env["gz.recepcao.log"]._gz_registrar(
                "mudou_saida_eletronica", campo=_("ligada") if depois else _("desligada"))


class GzRecepcaoSaida(models.AbstractModel):
    _name = "gz.recepcao.saida"
    _description = "Gestão de Contratos: exclusão de dependente ou cancelamento (só pelo servidor)"

    # ── a chave global ─────────────────────────────────────────────────
    @api.model
    def _gz_eletronica(self):
        return self.env["ir.config_parameter"].sudo().get_param(
            PARAMETRO_ELETRONICA, "False") == "True"

    # ── apoio ──────────────────────────────────────────────────────────
    @api.model
    def _gz_fuso(self, unidade):
        return pytz.timezone(unidade.partner_id.tz or "America/Sao_Paulo")

    @api.model
    def _gz_local(self, unidade, momento, formato="%d/%m/%Y às %H:%M"):
        if not momento:
            return ""
        return pytz.utc.localize(momento).astimezone(self._gz_fuso(unidade)).strftime(formato)

    @api.model
    def _gz_convenios(self, unidade):
        """Os convênios desta unidade (todos: o titular do sistema antigo pode estar num convênio
        sem o autoatendimento)."""
        return self.env["gz.recepcao.consulta"].sudo()._gz_convenios(unidade)

    @api.model
    def _gz_motivos(self, tipo):
        return MOTIVOS.get(tipo, ())

    @api.model
    def _gz_aberto(self, unidade, vinculo=None, cpf=""):
        """O termo de saída ainda sem assinatura deste titular nesta unidade (evita dois)."""
        dominio = Domain("company_id", "=", unidade.id) & Domain("gz_rc_saida", "!=", False) \
            & Domain("estado", "in", ESTADOS_A_ASSINAR)
        Contrato = self.env["gz.contrato"].sudo()
        if vinculo:
            return Contrato.search(dominio & Domain("vinculo_id", "=", vinculo.id), limit=1)
        candidatos = Contrato.search(dominio & Domain("vinculo_id", "=", False))
        return candidatos.filtered(lambda c: c.gz_rc_saida_antigo and so_digitos(
            c.gz_rc_saida_antigo.get("titular_cpf", "")) == cpf)[:1]

    @api.model
    def _gz_registro_do_pedido(self, unidade, vinculo):
        """O pedido de cancelamento registrado ("O associado quer cancelar?") deste contrato, dos
        últimos 30 dias e não revertido — a data dele é a que vale."""
        if not vinculo:
            return self.env["gz.recepcao.desistencia"]
        desde = fields.Datetime.now() - timedelta(days=DIAS_DO_REGISTRO)
        return self.env["gz.recepcao.desistencia"].sudo().search([
            ("empresa_id", "=", unidade.id), ("vinculo_id", "=", vinculo.id),
            ("data_pedido", ">=", desde), ("retencao_resultado", "=", False)],
            order="data_pedido asc", limit=1)

    # ── 1. buscar pelo CPF do titular ──────────────────────────────────
    @api.model
    def _gz_buscar(self, unidade, tipo, cpf):
        """{"erro", "modo": "titular"|"antigo", ...} — nada gravado."""
        if tipo not in dict(TIPOS_SAIDA):
            return {"erro": _("Escolha: excluir dependente ou cancelar o convênio.")}
        digitos = so_digitos(cpf if isinstance(cpf, str) else "")
        if len(digitos) != 11 or not cpf_valido(digitos):
            return {"erro": _("Digite o CPF completo e válido do titular (11 números).")}
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        convenios = self._gz_convenios(unidade)
        pessoa = self.env["gz.clinica.adesao"].sudo()._gz_paciente_por_cpf(digitos)
        base = {"erro": "", "tipo": tipo, "cpf": digitos, "aberto": self.env["gz.contrato"]}
        if pessoa:
            if not self.env["gz.recepcao.contrato"].sudo()._gz_cadastro_da_unidade(pessoa,
                                                                                   unidade):
                return {"erro": TEXTO_OUTRA_UNIDADE}
            vinculos = Vinculo.search([("paciente_id", "=", pessoa.id),
                                       ("convenio_id", "in", convenios.ids)], order="id desc")
            ativos = vinculos.filtered("ativo")
            titular = ativos.filtered(lambda v: v.tipo_titularidade == "titular")[:1]
            if not titular and ativos:
                # O9/Q49: o CPF de um dependente (a chave `chave`/`erro_codigo` leva a tela a
                # oferecer a saída assinada por ele, quando adulto — sem comparar o texto)
                return self._gz_so_o_titular(ativos[:1], unidade)
            if not titular and vinculos:
                return {"erro": _("O convênio deste CPF já está encerrado em %s. Não há o que "
                                  "excluir ou cancelar.") % unidade._gz_adesao_nome_unidade()}
            if titular:
                return dict(base, **self._gz_dados_titular(unidade, tipo, titular))
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("cpf", "=", digitos), ("company_id", "=", unidade.id),
             ("estado", "in", ESTADOS_ABERTOS)], limit=1)
        if pedido:
            return {"erro": _("Este CPF tem um pedido em andamento (%s), ainda não aprovado: não "
                              "há convênio para cancelar. Para desistir do pedido, use \"O "
                              "associado quer cancelar?\".") % pedido.name}
        return dict(base, modo="antigo", aberto=self._gz_aberto(unidade, cpf=digitos),
                    convenios=[{"id": c.id, "nome": c.name} for c in convenios])

    @api.model
    def _gz_so_o_titular(self, dependente, unidade=None):
        """O CPF de um dependente na busca: {"erro", "erro_codigo", "chave", "familia_url",
        "sair_url"}. `erro_codigo == "so_o_titular"` (e `chave == "dependente"`, a que o controlador
        do L4 lê): a tela testa a chave, nunca o texto.

        Obra 0512 (Q49, substitui a O9 de 08/11): o dependente ADULTO que quer sair por conta
        própria assina a PRÓPRIA saída — `sair_url` é a ação "Sair do convênio (assinado por ele)"
        da ficha da família (a mesma regra da linha dele: `_gz_acoes_da_pessoa`). Menor, sem data
        de nascimento ou de outra família da unidade: só o endereço da ficha (vazio sem titular)."""
        pessoa = dependente.paciente_id
        primeiro = primeiro_nome_seguro(pessoa.name or "") or _("a pessoa")
        titular = dependente._gz_vinculo_titular_da_familia()
        familia_url = "/recepcao/contratos/familia/%d" % titular.id if titular else ""
        sair_url = ""
        if titular:
            acoes = self.env["gz.recepcao.familia"]._gz_acoes_da_pessoa(
                unidade or self.env.company, titular, dependente, None)
            sair_url = next((a["url"] for a in acoes if a["codigo"] == "sair_proprio"), "")
        erro = TEXTO_SO_O_TITULAR
        if sair_url:
            erro = "%s %s" % (erro, TEXTO_SAIR_PELO_PROPRIO % primeiro)
        return {"erro": erro, "erro_codigo": ERRO_SO_O_TITULAR, "chave": "dependente",
                "familia_url": familia_url, "sair_url": sair_url}

    @api.model
    def _gz_dados_titular(self, unidade, tipo, titular):
        """O que a tela mostra do titular achado (e o que o salvar confere de novo)."""
        Editar = self.env["gz.recepcao.editar"]
        familia = Editar._gz_familia(titular).filtered(
            lambda v: v.paciente_id != titular.paciente_id)
        dependentes = []
        for dep in familia:
            # RA-1 (Q60): a recusa PRONTA do núcleo, a mesma frase de todo canal
            dependentes.append({"id": dep.id, "nome": dep.paciente_id.name or "",
                                "bloqueio": dep.sudo()._gz_recusa_saida()})
        nome = titular.paciente_id.name or ""
        dados = {"modo": "titular", "vinculo": titular, "nome": nome,
                 "primeiro": primeiro_nome_seguro(nome),
                 "uc": titular.uc_id.numero or titular.numero_identificacao or "",
                 "plano": titular.plano_id.name or "",
                 "convenio": titular.convenio_id.name or "",
                 "dependentes": dependentes,
                 "aberto": self._gz_aberto(unidade, vinculo=titular),
                 "consultas": self._gz_consultas(unidade, titular,
                                                 familia if tipo == "cancelamento" else None)}
        if tipo == "cancelamento":
            dados.update(self._gz_multa(unidade, titular))
            # D3 e C7 (O2A): as consultas marcadas de quem perde o convênio (a mesma conta do
            # cancelamento, todas as unidades), com a escolha; e o que estava aberto e encerra
            dados["consultas"] = [
                {"id": c.id, "paciente_id": c.paciente_id.id, "nome": c.paciente_id.name or "",
                 "quando": self._gz_local(unidade, c.data_hora)}
                for c in titular.sudo()._gz_consultas_da_saida()]
            dados["abertos"] = titular.sudo()._gz_abertos_da_familia()
        return dados

    @api.model
    def _gz_consultas(self, unidade, titular, pessoas=None):
        """As consultas já marcadas (a pessoa decide: manter pelo preço particular ou desmarcar).
        Exclusão: a tela filtra pelas pessoas marcadas; aqui, todas as da família."""
        familia = self.env["gz.recepcao.editar"]._gz_familia(titular)
        pacientes = (familia.paciente_id | titular.paciente_id)
        consultas = self.env["gz.clinica.consulta"].sudo().search(
            [("paciente_id", "in", pacientes.ids), ("company_id", "=", unidade.id),
             ("estado", "=", "agendada"),
             ("data_hora", ">=", fields.Datetime.now())], order="data_hora", limit=20)
        return [{"paciente_id": c.paciente_id.id, "nome": c.paciente_id.name or "",
                 "quando": self._gz_local(unidade, c.data_hora)} for c in consultas]

    @api.model
    def _gz_multa(self, unidade, titular):
        """O pedido (a data que vale), os 7 dias e a multa — como o termo vai sair."""
        registro = self._gz_registro_do_pedido(unidade, titular)
        agora = fields.Datetime.now()
        momento = registro.data_pedido if registro else agora
        fuso = self._gz_fuso(unidade)
        dia = pytz.utc.localize(momento).astimezone(fuso).date()
        Desistencia = self.env["gz.recepcao.desistencia"].sudo()
        assinatura_em, adesao_em = Desistencia._gz_assinatura(titular,
                                                              self.env["gz.clinica.adesao"])
        prazo = Desistencia._gz_prazo(unidade, assinatura_em, adesao_em)
        isenta = bool(prazo and dia <= prazo)
        valor, meses = (0.0, 0) if isenta else titular.gz_calcular_multa(dia)
        declarado = sem_confirmar = canal = False
        if isenta and Desistencia._gz_retroativo(momento, agora):
            # SEG-2 (D7; dono 24/11 15:34): a isenção veio de uma data DECLARADA para trás. Se na
            # hora de agora a saída tem multa, a isenção depende só daquela data: o termo traz as
            # DUAS situações (confirmada, sem multa; não confirmada, a multa de agora), o convênio
            # cancela na assinatura e a multa espera o gestor (V4, `_gz_rc_multa_a_conferir`). A
            # data do pedido continua a declarada; a de agora vale se ela não se confirmar.
            dia_agora = pytz.utc.localize(agora).astimezone(fuso).date()
            valor_agora, meses_agora = (0.0, 0) if (prazo and dia_agora <= prazo) \
                else titular.gz_calcular_multa(dia_agora)
            if valor_agora:
                declarado, sem_confirmar, canal = momento, agora, registro.canal or False
                isenta, valor, meses = False, valor_agora, meses_agora
        return {"pedido_em": momento, "pedido_texto": self._gz_local(unidade, momento),
                "registro": registro.name if registro else "",
                "prazo_texto": prazo.strftime("%d/%m/%Y") if prazo else "",
                "isenta": isenta, "multa": valor or 0.0, "meses": meses or 0,
                "multa_texto": _moeda(valor), "declarado_em": declarado,
                "declarado_texto": self._gz_local(unidade, declarado) if declarado else "",
                "declarado_canal": canal, "sem_confirmar_em": sem_confirmar,
                "declarado_whatsapp": canal == "whatsapp"}

    # ── 2. salvar o termo ──────────────────────────────────────────────
    @api.model
    def _gz_previa_exclusao(self, ator, achado, dependentes_ids, isentar=""):
        """REAUD-1 (C3; decisão do dono de 15/12): o "o que vai acontecer" do "Tirar dependente" —
        a PRÉVIA DO MOTOR (`excluir`, com quem sai junto), igual à do "Sair do convênio": as
        frases (a multa de quem sai, pela regra única; a mensalidade; a volta), a recusa e a
        versão que o "Salvar" devolve ao `efetivar`. `isentar`: o motivo da isenção da multa
        (Q-C: só o gestor — a tela oferece a quem `_gz_pode_isentar_multa` deixa; o motor confere
        de novo). Nada é gravado. {"erro", "frases", "multa", "versao", "pode_isentar", "deps",
        "isentar"}."""
        permitidos = [d["id"] for d in achado.get("dependentes") or []]
        escolhidos = [i for i in (dependentes_ids or []) if i in permitidos]
        Familia = self.env["gz.clinica.familia"]
        ator_motor = self.env["gz.recepcao.porta"]._gz_ator_motor(ator)
        vazio = {"erro": "", "frases": [], "multa": {}, "versao": "", "deps": escolhidos,
                 "isentar": isentar or "",
                 "pode_isentar": Familia._gz_pode_isentar_multa(ator_motor)}
        if not escolhidos:
            return dict(vazio, erro=TEXTO_MARQUE_QUEM_SAI)
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        previa = Familia.previa("excluir", Vinculo.browse(escolhidos[0]), ator_motor,
                                self._gz_dados_da_exclusao(escolhidos, isentar))
        if not previa["pode"]:
            return dict(vazio, erro=(previa["recusa"] or {}).get("texto") or "")
        return dict(vazio, frases=list(previa["frases"]), multa=previa["multa"],
                    versao=previa["versao"])

    @api.model
    def _gz_dados_da_exclusao(self, escolhidos, isentar="", motivo="", eletronica=False):
        """Os `dados` do `excluir` do motor pelo FR14 — os MESMOS na prévia e no salvar (a versão
        os inclui): quem sai junto e, do gestor, a isenção com o motivo (Q-C)."""
        dados = {"motivo": motivo, "junto": list(escolhidos[1:]),
                 "balcao": {"eletronica": bool(eletronica)}}
        if isentar:
            dados["isentar"] = isentar
        return dados

    @api.model
    def _gz_salvar(self, ator, tipo, cpf, motivo, dependentes_ids, antigo, eletronica, codigo,
                   desmarcar=None, versao=None, isentar=""):
        """{"ok", "repetido", "erro", "termo"} — com o código de ato, num savepoint. `desmarcar`
        (cancelamento, D3): ids das consultas marcadas que a família pediu para desmarcar.
        REAUD-1 (C3): no "Tirar dependente", `versao` é a da prévia do motor que a tela mostrou
        (None: a API em Python, sem tela — a desta requisição) e `isentar`, o motivo da isenção
        da multa que a prévia mostrou (Q-C, só o gestor)."""
        Ato = self.env["gz.recepcao.ato"]
        Log = self.env["gz.recepcao.log"]
        vazio = self.env["gz.contrato"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": _("Recarregue a página e tente de "
                                                              "novo."), "termo": vazio}
        if Log._gz_contar("saida_salvou") >= SAIDAS_POR_HORA:
            return {"ok": False, "repetido": False, "erro": TEXTO_TETO, "termo": vazio}
        unidade = ator.unidade
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, "saida_salvou"):
                    return {"ok": True, "repetido": True, "erro": "", "termo": vazio}
                achado = self._gz_buscar(unidade, tipo, cpf)
                if achado["erro"]:
                    raise UserError(achado["erro"])
                pelo_motor = achado["modo"] == "titular" and tipo == "exclusao"
                if achado["aberto"] and not pelo_motor:
                    raise UserError(_("Já existe o termo %s deste titular esperando a "
                                      "assinatura. Abra-o na lista \"Esperando o papel "
                                      "assinado\".") % achado["aberto"].name)
                motivos = dict(self._gz_motivos(tipo))
                if motivo not in motivos:
                    raise UserError(_("Escolha o motivo."))
                if eletronica and (not self._gz_eletronica() or achado["modo"] != "titular"):
                    raise UserError(_("A assinatura eletrônica destes termos está desligada. "
                                      "Imprima o termo para assinar em papel."))
                if pelo_motor:
                    termo = self._gz_excluir_pelo_motor(ator, achado, motivos[motivo],
                                                        dependentes_ids, eletronica, codigo,
                                                        versao=versao, isentar=isentar)
                elif achado["modo"] == "titular":
                    termo = self._gz_criar_do_titular(unidade, achado, motivos[motivo],
                                                      dependentes_ids, desmarcar)
                else:
                    termo = self._gz_criar_antigo(unidade, achado, tipo, motivos[motivo], antigo)
                if termo.sudo().estado == "rascunho":
                    termo.sudo().action_gerar_documento()
                if eletronica:
                    termo.sudo()._gz_termo_enviar_agora()
                    termo.invalidate_recordset()
                    if termo.sudo().envio_erro:
                        raise UserError(_("O termo não pôde ser enviado: %s")
                                        % termo.sudo().envio_erro)
                self._gz_nota(termo, _("Termo %(t)s gerado na Gestão de Contratos por %(u)s "
                                       "(%(m)s). %(como)s") % {
                    "t": termo.name, "u": self.env.user.sudo().name or "",
                    "m": motivos[motivo],
                    "como": _("Enviado ao titular para assinar no celular.") if eletronica
                    else _("Para imprimir e assinar em papel, na unidade.")})
                Log._gz_registrar("saida_salvou", empresa=unidade, campo=termo.name)
        except UserError as erro:
            from .acoes import texto_do_erro
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro), "termo": vazio}
        return {"ok": True, "repetido": False, "erro": "", "termo": termo}

    @api.model
    def _gz_excluir_pelo_motor(self, ator, achado, motivo, dependentes_ids, eletronica, codigo,
                               versao=None, isentar=""):
        """E5 (obra ARQ F3, etapa 3): "Tirar dependente" pelo MOTOR (`excluir`, com quem sai
        junto no mesmo termo): o balcão só diz quem foi marcado (dos desta família) e o motivo; as
        regras (Q60, o termo da família esperando assinatura, a multa), a trava e o termo da FR14
        são do motor e do gancho `_gz_motor_gerar_termo`. REAUD-1 (C3): a versão é a da prévia
        que a tela mostrou (`_gz_previa_exclusao`); None = a desta requisição."""
        permitidos = [d["id"] for d in achado["dependentes"]]
        escolhidos = [i for i in (dependentes_ids or []) if i in permitidos]
        if not escolhidos:
            raise UserError(TEXTO_MARQUE_QUEM_SAI)
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo()
        resultado = self.env["gz.recepcao.porta"]._gz_motor(
            ator, "excluir", Vinculo.browse(escolhidos[0]),
            self._gz_dados_da_exclusao(escolhidos, isentar, motivo, eletronica), versao, codigo)
        if not resultado["ok"]:
            raise UserError(texto_resultado(resultado))
        return self.env["gz.contrato"].sudo().browse(resultado["termo_ids"][:1])

    @api.model
    def _gz_nota(self, termo, texto):
        termo = termo.sudo()
        termo.message_post(body=texto, subtype_xmlid="mail.mt_note",
                           author_id=self.env.user.partner_id.id)
        if termo.vinculo_id:
            termo.vinculo_id.paciente_id.with_context(gz_registro_clinico=True).message_post(
                body=texto, subtype_xmlid="mail.mt_note", author_id=self.env.user.partner_id.id)

    @api.model
    def _gz_versao(self, tipo, xmlid):
        tipo_termo = self.env.ref(xmlid, raise_if_not_found=False)
        modelo = self.env["gz.contrato.modelo"].sudo().browse(int(
            self.env["ir.config_parameter"].sudo().get_param(
                "gz_termos.%s_modelo_id" % tipo, "0") or 0)).exists() \
            if xmlid in XMLID_TIPO.values() else self.env["gz.contrato.modelo"]
        if tipo_termo and modelo and modelo.tipo_id != tipo_termo:
            modelo = self.env["gz.contrato.modelo"]
        modelo = modelo or (tipo_termo.modelo_id if tipo_termo else False)
        if not modelo and tipo_termo:
            # o "Modelo padrão" do tipo fica vazio quando o tipo nasce num -u (o noupdate do XML não
            # religa o registro criado no mesmo arquivo): o modelo DESTE tipo
            modelo = self.env["gz.contrato.modelo"].sudo().search(
                [("tipo_id", "=", tipo_termo.id)], order="id", limit=1)
        versao = modelo.versao_atual_id if modelo else False
        if not tipo_termo or not versao:
            raise UserError(_("O modelo do termo não está configurado (Contratos › Modelos). "
                              "Avise o administrador."))
        return tipo_termo, versao

    @api.model
    def _gz_criar_do_titular(self, unidade, achado, motivo, dependentes_ids, desmarcar=None,
                             assina_dependente=False):
        """O termo do titular achado. `assina_dependente` (Q49, só do servidor: "Sair do convênio
        (assinado por ele)"): a exclusão de UMA pessoa, assinada por ELA — a marca
        `gz_saida_assina_dependente` faz o `gz_contratos_clinica` (`_gz_termo_assinante`) pôr o
        dependente como contratante."""
        titular = achado["vinculo"]
        tipo = achado["tipo"]
        # O titular é travado (e tocado): duas recepcionistas ao mesmo tempo → a segunda espera e
        # encontra o termo da primeira (o "aberto").
        self.env["gz.recepcao.editar"]._gz_travar_vinculo(titular)
        if self._gz_aberto(unidade, vinculo=titular):
            raise UserError(_("Já existe um termo deste titular esperando a assinatura."))
        saem = self.env["gz.clinica.paciente.convenio"].sudo()
        if tipo == "exclusao":
            permitidos = {d["id"]: d for d in achado["dependentes"]}
            escolhidos = [i for i in (dependentes_ids or []) if i in permitidos]
            if not escolhidos:
                raise UserError(TEXTO_MARQUE_QUEM_SAI)
            for i in escolhidos:
                if permitidos[i]["bloqueio"]:
                    raise UserError(permitidos[i]["bloqueio"])     # RA-1: a frase do núcleo
            saem = saem.browse(escolhidos)
        tipo_termo, versao = self._gz_versao(tipo, XMLID_TIPO[tipo])
        criador = titular.sudo().with_company(unidade)
        if assina_dependente:
            if tipo != "exclusao" or len(saem) != 1:
                raise UserError(_("A saída assinada pelo próprio dependente é de uma pessoa só."))
            criador = criador.with_context(gz_saida_assina_dependente=MARCA)
        termo = criador._gz_termo_criar(tipo_termo, versao, titular, saem)
        if not termo:
            raise UserError(_("O termo não pôde ser gerado. Tente de novo."))
        valores = {"envio_pendente": False, "gz_rc_saida": tipo, "gz_rc_saida_motivo": motivo,
                   "gz_rc_saida_por_id": self.env.uid}
        if tipo == "exclusao":
            # o caminho que já existia (R4): o dependente sai quando o termo é assinado
            valores["gz_rc_exclusao_motivo"] = motivo[:120]
        else:
            valores.update({"gz_rc_saida_pedido_em": achado["pedido_em"],
                            "gz_rc_saida_declarado_em": achado.get("declarado_em") or False,
                            "gz_rc_saida_declarado_canal": achado.get("declarado_canal") or False,
                            "gz_rc_saida_sem_confirmar_em": achado.get("sem_confirmar_em") or False,
                            "gz_rc_saida_isenta": achado["isenta"],
                            "gz_rc_saida_multa": achado["multa"],
                            "gz_rc_saida_meses": achado["meses"],
                            # D3 (O2A): só as consultas que a busca mostrou
                            "gz_rc_saida_desmarcar": sorted(
                                {c["id"] for c in achado.get("consultas") or []}
                                & {i for i in (desmarcar or []) if isinstance(i, int)}),
                            "data_efeito": pytz.utc.localize(achado["pedido_em"]).astimezone(
                                self._gz_fuso(unidade)).date()})
        termo.sudo().write(valores)
        if tipo == "exclusao":
            termo.sudo().write({"gz_rc_saida_pedido_em": fields.Datetime.now()})
        return termo

    @api.model
    def _gz_criar_antigo(self, unidade, achado, tipo, motivo, antigo):
        """O termo do SISTEMA ANTIGO: os dados digitados só no termo (nenhum cadastro)."""
        antigo = antigo or {}
        nome = _limpo(antigo.get("nome"))
        uc = _limpo(antigo.get("uc"), 30)
        if len(nome.split()) < 2:
            raise UserError(_("Digite o nome completo do titular."))
        if len(so_digitos(uc)) < 4:
            raise UserError(_("Digite a UC (o número da unidade consumidora na conta de luz)."))
        convenios = self._gz_convenios(unidade)
        convenio = convenios.filtered(lambda c: c.id == antigo.get("convenio_id"))[:1]
        if not convenio:
            convenio = convenios[:1] if len(convenios) == 1 else convenios.browse()
        if not convenios:
            raise UserError(_("Esta unidade não tem convênio cadastrado (\"Unidade que atende\"). "
                              "Avise o administrador."))
        if not convenio:
            raise UserError(_("Escolha o convênio."))
        adesao = antigo.get("adesao")
        if adesao:
            try:
                adesao = fields.Date.to_date(adesao)
            except (TypeError, ValueError):
                raise UserError(_("Confira a data de adesão.")) from None
            if adesao > unidade._gz_hoje():
                raise UserError(_("A data de adesão não pode ser no futuro."))
        pessoas = [p for p in (_limpo(n) for n in (antigo.get("pessoas") or [])[:DEPENDENTES_MAX])
                   if p]
        if tipo == "exclusao" and not pessoas:
            raise UserError(_("Digite o nome de quem sai do contrato."))
        agora = fields.Datetime.now()
        tipo_termo, versao = self._gz_versao(tipo, XMLID_TIPO_ANTIGO[tipo])
        dados = {"titular_nome": nome, "titular_cpf": achado["cpf"], "uc": uc,
                 "cpf": cpf_formatado(achado["cpf"]),
                 "convenio": convenio.name or "",
                 "adesao": adesao.strftime("%d/%m/%Y") if adesao else _("não informada"),
                 "pessoas": ", ".join(pessoas) if pessoas else _("todo o grupo familiar"),
                 "motivo": motivo,
                 "data_pedido": self._gz_local(unidade, agora, "%d/%m/%Y")}
        return self.env["gz.contrato"].sudo().with_company(unidade).create({
            "tipo_id": tipo_termo.id, "versao_id": versao.id, "company_id": unidade.id,
            "envio_pendente": False,
            "gz_rc_saida": tipo, "gz_rc_saida_motivo": motivo, "gz_rc_saida_antigo": dados,
            "gz_rc_saida_pedido_em": agora, "gz_rc_saida_por_id": self.env.uid,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": nome,
                                  "documento": achado["cpf"]})]})

    # ── o termo da unidade ─────────────────────────────────────────────
    @api.model
    def _gz_termo(self, unidade, termo_id):
        """O termo de saída DESTA unidade, ou vazio (a rota responde o 404 neutro)."""
        if not unidade or not isinstance(termo_id, int):
            return self.env["gz.contrato"]
        return self.env["gz.contrato"].sudo().search(
            [("id", "=", termo_id), ("company_id", "=", unidade.id),
             ("gz_rc_saida", "!=", False)], limit=1)

    @api.model
    def _gz_ficha(self, unidade, termo):
        """O que a página do termo mostra."""
        termo = termo.sudo()
        nome, cpf = termo._gz_rc_saida_titular()
        rotulos = dict(termo._fields["estado"]._description_selection(self.env))
        pessoas = ""
        if termo.gz_rc_saida == "exclusao":
            pessoas = termo.gz_rc_saida_antigo.get("pessoas", "") if termo.gz_rc_saida_antigo \
                else ", ".join(p.name for p in termo.dependente_vinculo_ids.paciente_id if p.name)
        return {
            "id": termo.id, "numero": termo.name or "", "tipo": termo.gz_rc_saida,
            "tipo_texto": dict(TIPOS_SAIDA).get(termo.gz_rc_saida, ""),
            "nome": nome, "cpf": cpf_formatado(cpf),
            "uc": termo._gz_rc_saida_uc(), "pessoas": pessoas,
            "antigo": bool(termo.gz_rc_saida_antigo), "motivo": termo.gz_rc_saida_motivo or "",
            "estado": termo.estado, "estado_texto": rotulos.get(termo.estado, termo.estado),
            "a_assinar": termo.estado in ESTADOS_A_ASSINAR,
            "eletronica": termo.estado == "em_assinatura",
            "papel": termo.estado in ("rascunho", "gerado"),
            "assinado": termo.estado == "assinado",
            "pedido_texto": self._gz_local(unidade, termo.gz_rc_saida_pedido_em),
            "isenta": termo.gz_rc_saida_isenta,
            "multa_texto": _moeda(termo.gz_rc_saida_multa),
            # SEG-2: a data declarada a confirmar (as duas situações) e o print do WhatsApp
            "declarado_texto": termo._gz_rc_declarado_texto(),
            "pede_print": bool(termo.gz_rc_saida_declarado_em)
            and termo.gz_rc_saida_declarado_canal == "whatsapp",
            "tem_print": bool(termo.gz_rc_saida_print),
            "resultado": termo.gz_rc_saida_resultado or (
                _("Termo do sistema antigo assinado e guardado. Avise a cooperativa para parar a "
                  "cobrança.") if termo.gz_rc_saida_antigo and termo.estado == "assinado" else ""),
            "efeito_falhou": termo.efeito_estado == "falhou",
            "efeito_mensagem": termo.efeito_mensagem or "",
            "coop_pendente": termo.estado == "assinado" and termo.efeito_estado != "falhou"
            and not termo.gz_rc_saida_coop_em,
            "coop_texto": termo._gz_rc_saida_lembrete(),
            "coop_avisada": self._gz_local(unidade, termo.gz_rc_saida_coop_em),
            # BUG-11 / G6: quem saiu com 18 anos ou mais pode abrir o contrato dele
            "contrato_novo": self._gz_contrato_novo_botoes(unidade, termo),
            # Q49: quem assina no papel (o titular; ou o próprio dependente que pede a saída)
            "assinante": termo._gz_rc_saida_assinante()[1],
            "pelo_proprio": bool(termo._gz_rc_saida_assinante()[3]),
        }

    @api.model
    def _gz_listas(self, unidade):
        """{"aguardando": [...], "cooperativa": [...]} — os termos de saída da unidade."""
        Contrato = self.env["gz.contrato"].sudo()
        base = Domain("company_id", "=", unidade.id) & Domain("gz_rc_saida", "!=", False)
        aguardando = Contrato.search(base & Domain("estado", "in", ESTADOS_A_ASSINAR),
                                     order="id desc", limit=50)
        coop = Contrato.search(base & Domain("estado", "=", "assinado")
                               & Domain("gz_rc_saida_coop_em", "=", False)
                               & Domain("efeito_estado", "!=", "falhou"), order="id", limit=50)
        return {"aguardando": [self._gz_ficha(unidade, t) for t in aguardando],
                "cooperativa": [self._gz_ficha(unidade, t) for t in coop]}

    # ── BUG-11: "Abrir um Contrato novo para {nome}" (G6) ──────────────
    @api.model
    def _gz_saiu_adulto(self, unidade, termo):
        """Os vínculos que ESTE termo de exclusão, assinado e concluído, tirou da família e que têm
        18 anos ou mais no dia da unidade (quem pode ter contrato próprio)."""
        termo = termo.sudo()
        tipo = self.env.ref(XMLID_TIPO["exclusao"], raise_if_not_found=False)
        if not tipo or termo.tipo_id != tipo or termo.estado != "assinado" \
                or termo.efeito_estado == "falhou":
            return self.env["gz.clinica.paciente.convenio"].sudo()
        hoje = unidade._gz_hoje()
        return termo.dependente_vinculo_ids.filtered(
            lambda v: not v.ativo and v.paciente_id.data_nascimento
            and fez_18_em(v.paciente_id.data_nascimento) <= hoje)

    @api.model
    def _gz_contrato_novo_botoes(self, unidade, termo):
        """[{"nome", "url"}] — um botão por pessoa que saiu com 18 anos ou mais."""
        return [{"nome": primeiro_nome_seguro(v.paciente_id.name or "") or v.paciente_id.name or "",
                 "url": "/recepcao/contratos/contrato/novo?de=%d&p=%d" % (termo.id, v.id)}
                for v in self._gz_saiu_adulto(unidade, termo)]

    @api.model
    def _gz_contrato_novo_de(self, unidade, termo_id, vinculo_id=None):
        """Os dados do Contrato novo de quem saiu (`de` = o termo de exclusão; `p` = o vínculo de
        quem saiu): {"nome", "cpf", "nascimento"} — nunca o contato (G6: "O celular e o e-mail você
        confirma com a pessoa"). Termo de outra unidade, não assinado ou pessoa que não saiu por ele
        → {} (o formulário abre vazio)."""
        if not unidade or not isinstance(termo_id, int):
            return {}
        termo = self.env["gz.contrato"].sudo().search(
            [("id", "=", termo_id), ("company_id", "=", unidade.id)], limit=1)
        saiu = self._gz_saiu_adulto(unidade, termo) if termo else termo
        if not saiu:
            return {}
        if isinstance(vinculo_id, int):
            saiu = saiu.filtered(lambda v: v.id == vinculo_id)
        elif len(saiu) > 1:
            return {}
        if len(saiu) != 1:
            return {}
        pessoa = saiu.paciente_id
        return {"nome": pessoa.name or "", "cpf": cpf_formatado(pessoa.vat),
                "nascimento": pessoa.data_nascimento.isoformat()}

    # ── 3. imprimir ────────────────────────────────────────────────────
    @api.model
    def _gz_pdf(self, ator, termo):
        """(bytes, nome) do termo para imprimir (com a folha de assinatura) ou (False, False)."""
        termo = termo.sudo()
        if termo.estado not in ("rascunho", "gerado"):
            return False, False
        if not termo.pdf:
            termo.action_gerar_documento()
        original = base64.b64decode(termo.pdf) if termo.pdf else b""
        if not original:
            return False, False
        folha = self._gz_folha(ator.unidade, termo)
        try:
            from odoo.tools.pdf import merge_pdf
            conteudo = merge_pdf([original, folha])
        except Exception:  # noqa: BLE001 — sem juntar (PDF estranho), vai o termo sozinho
            _logger.warning("GZ recepção: a folha de assinatura não entrou no termo %s",
                            termo.name, exc_info=True)
            conteudo = original
        self.env["gz.recepcao.log"]._gz_registrar("saida_imprimiu", empresa=ator.unidade,
                                                  campo=termo.name or "")
        return conteudo, "%s-para-assinar.pdf" % (termo.name or "termo").replace("/", "-")

    @api.model
    def _gz_folha(self, unidade, termo):
        """A folha final: nome, CPF, o documento com foto conferido, a assinatura e a data."""
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas

        rotulo, nome, cpf, do_dependente = termo._gz_rc_saida_assinante()
        cpf = cpf_formatado(cpf)
        saida = io.BytesIO()
        folha = canvas.Canvas(saida, pagesize=A4, pageCompression=0)
        largura, altura = A4
        x, y = 22 * mm, altura - 30 * mm
        folha.setTitle("Assinatura do termo %s" % (termo.name or ""))
        folha.setFont("Helvetica-Bold", 14)
        folha.drawString(x, y, "ASSINATURA DO TERMO %s" % (termo.name or ""))
        folha.setFont("Helvetica", 10.5)
        linhas = (
            "Via impressa para assinatura em papel, na unidade, com documento com foto conferido.",
            "Para esta via vale a assinatura à mão abaixo.",
            "",
            "Declaro que li este termo, que os dados estão corretos e que o assino de próprio punho.",
        )
        y -= 12 * mm
        for texto in linhas:
            folha.drawString(x, y, texto)
            y -= 6 * mm
        y -= 6 * mm
        folha.drawString(x, y, "%s: %s" % (rotulo, nome))
        y -= 7 * mm
        folha.drawString(x, y, "CPF: %s" % (cpf or "—"))
        y -= 7 * mm
        folha.drawString(x, y, "Unidade: %s" % (unidade._gz_adesao_nome_unidade() or
                                                  unidade.name or ""))
        y -= 12 * mm
        folha.drawString(x, y, "Documento com foto conferido (tipo e 4 últimos números): "
                               "____________________")
        y -= 24 * mm
        folha.line(x, y, largura - 22 * mm, y)
        folha.drawString(x, y - 5 * mm, "Assinatura de quem pede a própria saída" if do_dependente
                         else "Assinatura do titular")
        y -= 24 * mm
        folha.drawString(x, y, "Data: ______ / ______ / __________")
        folha.drawString(x + 95 * mm, y, "Atendido por: ______________________")
        y -= 20 * mm
        folha.setFont("Helvetica", 9)
        folha.drawString(x, y, "Depois de assinado, a recepção anexa a foto ou o PDF deste papel "
                               "no termo %s (Alterar dependentes ou editar contrato)." % (termo.name or ""))
        folha.showPage()
        folha.save()
        return saida.getvalue()

    # ── 4. anexar o papel assinado (e a saída acontece) ────────────────
    @api.model
    def _gz_anexar(self, ator, termo, bruto, nome, codigo, print_bruto=b"", print_nome=""):
        """{"ok", "repetido", "erro"} — o papel conferido, o termo assinado e o efeito.

        SEG-2 (dono, 24/11 15:34): `print_bruto` é o print opcional da mensagem do pedido (canal
        WhatsApp com a data declarada): conferido como o papel e guardado no termo para o
        gestor."""
        def fazer():
            alvo = termo.sudo()
            if alvo.estado not in ("rascunho", "gerado"):
                raise UserError(_("Este termo não está esperando o papel assinado."))
            if not bruto:
                raise UserError(_("O arquivo não chegou. Tire a foto do termo assinado (ou escolha "
                                  "o PDF) de novo."))
            try:
                arquivo, _tipo = arquivos_pedido.conferir_arquivo(bruto, True, DOCS_MAX_BYTES)
            except arquivos_pedido.ArquivoRecusado as recusa:
                raise UserError(self.env["gz.clinica.adesao"]._gz_frase_arquivo_recusado(
                    recusa.motivo, "o termo assinado", True)) from None
            if print_bruto and alvo.gz_rc_saida_declarado_em:
                try:
                    imagem, _tipo = arquivos_pedido.conferir_arquivo(print_bruto, True,
                                                                    DOCS_MAX_BYTES)
                except arquivos_pedido.ArquivoRecusado as recusa:
                    raise UserError(self.env["gz.clinica.adesao"]._gz_frase_arquivo_recusado(
                        recusa.motivo, "o print da mensagem", True)) from None
                alvo.write({"gz_rc_saida_print": base64.b64encode(imagem),
                            "gz_rc_saida_print_nome": (print_nome or "print_pedido")[:120]})
            if alvo.estado == "rascunho":
                alvo.action_gerar_documento()
            # A regra ainda permite a saída? (antes de o papel virar a prova)
            alvo._gz_validar_efeito()
            alvo._gz_assinar_em_papel(arquivo, nome or "")
            alvo.invalidate_recordset()
            if alvo.efeito_estado == "falhou":
                raise UserError(_("O termo não pôde ser concluído: %s")
                                % (alvo.efeito_mensagem or ""))
        return self._gz_ato(ator, termo, "saida_anexou", codigo, fazer)

    @api.model
    def _gz_avisei(self, ator, termo, codigo):
        def fazer():
            alvo = termo.sudo()
            if alvo.estado != "assinado" or alvo.efeito_estado == "falhou" \
                    or alvo.gz_rc_saida_coop_em:
                raise UserError(_("Este lembrete já foi marcado como avisado."))
            agora = fields.Datetime.now()
            alvo.write({"gz_rc_saida_coop_em": agora, "gz_rc_saida_coop_por_id": self.env.uid})
            self._gz_nota(alvo, _("Cooperativa avisada pela recepção: %(o)s. Por %(q)s em %(h)s.")
                          % {"o": alvo._gz_rc_saida_lembrete(),
                             "q": self.env.user.sudo().name or "",
                             "h": self._gz_local(ator.unidade, agora)})
        return self._gz_ato(ator, termo, "saida_cooperativa", codigo, fazer)

    @api.model
    def _gz_resolver_divergencia(self, ator, linha, codigo):
        """REV-1 (correção 1 da obra 0512): o "Marcar resolvida" da divergência da remessa no
        balcão — a gravação do núcleo (`_gz_marcar_resolvida`, a mesma do botão do backend), com
        o ato de uma vez só e o registro da área. Quem chama já passou pela porta da unidade."""
        def fazer():
            if not linha.sudo()._gz_marcar_resolvida(ator.usuario.sudo()):
                raise UserError(_("Esta divergência já foi marcada como resolvida."))
        return self._gz_ato(ator, linha, "resolveu_divergencia", codigo, fazer,
                            campo="%s %s" % (linha.sudo().competencia or "",
                                             linha.sudo().nome or ""))

    @api.model
    def _gz_descartar(self, ator, termo, codigo):
        """O termo gerado por engano (ou que perdeu o sentido): cancelado, nunca apagado."""
        def fazer():
            alvo = termo.sudo()
            if alvo.estado not in ESTADOS_A_ASSINAR:
                raise UserError(_("Termo assinado não se descarta: ele é a prova da saída."))
            alvo.action_cancelar()
            self._gz_nota(alvo, _("Termo %(t)s descartado na Gestão de Contratos por %(u)s.") % {
                "t": alvo.name, "u": self.env.user.sudo().name or ""})
        return self._gz_ato(ator, termo, "saida_descartou", codigo, fazer)

    @api.model
    def _gz_ato(self, ator, termo, ato, codigo, fazer, campo=None):
        Ato = self.env["gz.recepcao.ato"]
        if not Ato._gz_valido(codigo):
            return {"ok": False, "repetido": False, "erro": _("Recarregue a página e tente de "
                                                              "novo.")}
        try:
            with self.env.cr.savepoint():
                if not Ato._gz_marcar(codigo, ato):
                    return {"ok": True, "repetido": True, "erro": ""}
                fazer()
                self.env["gz.recepcao.log"]._gz_registrar(
                    ato, empresa=ator.unidade,
                    campo=campo if campo is not None else (termo.sudo().name or ""))
        except UserError as erro:
            from .acoes import texto_do_erro
            return {"ok": False, "repetido": False, "erro": texto_do_erro(erro)}
        return {"ok": True, "repetido": False, "erro": ""}

    # ── a lista da área: os lembretes e os que esperam o papel ─────────
    @api.model
    def _gz_resumo(self, unidade):
        """{"aguardando": n, "cooperativa": [{"id", "numero", "nome", "texto"}]}."""
        if not unidade:
            return {"aguardando": 0, "cooperativa": []}
        Contrato = self.env["gz.contrato"].sudo()
        base = Domain("company_id", "=", unidade.id) & Domain("gz_rc_saida", "!=", False)
        coop = Contrato.search(base & Domain("estado", "=", "assinado")
                               & Domain("gz_rc_saida_coop_em", "=", False)
                               & Domain("efeito_estado", "!=", "falhou"), order="id", limit=20)
        return {"aguardando": Contrato.search_count(base & Domain("estado", "in",
                                                                  ESTADOS_A_ASSINAR)),
                "cooperativa": [{"id": t.id, "numero": t.name or "",
                                 "nome": t._gz_rc_saida_titular()[0],
                                 "texto": t._gz_rc_saida_lembrete()} for t in coop]}
