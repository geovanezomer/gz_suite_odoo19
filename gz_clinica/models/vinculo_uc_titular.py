# -*- coding: utf-8 -*-
"""P1 da onda 1 (C1 / ENG-1 / ODO-2 / BUG-01; porte do `vinculo_uc_titular.py` do Odoo 20):
**um titular só por UC, no mesmo convênio** — garantido no MODELO e no BANCO.

Antes (main 959b622) a regra morava só nas telas do balcão (`gz.recepcao.editar._gz_uc_ocupada`)
e no aditivo (`gz_uc_em_outra_familia`): a ficha (UC e "Ativo" editáveis na lista), a "Solicitação
de convênio" do portal e a aprovação do site no Odoo passavam por cima, e a remessa sem CPF escolhia
"o 1º titular ativo" — cancelando a família errada, com multa.

* **A chave** `gz_uc_chave` (gravada e indexada): os dígitos da UC sem os zeros à esquerda
  (`uc.uc_chave`) — da UC importada (`uc_id.numero_digitos`) ou, sem ela, do número digitado. Só se
  preenche quando o convênio é por UC (`convenio_is_cooperativa`): nos outros convênios o número é a
  carteirinha. (Em produção, 24/11/2026, os cinco convênios são cooperativas.)
* **A garantia** é o índice único parcial `_gz_um_titular_por_uc` sobre (convênio, chave) dos
  TITULARES ATIVOS que não são legado. **D11 (dono, 24/11/2026; A1 do 20):** recusa no MESMO
  convênio; em OUTRO convênio só ALERTA (`gz_uc_alerta`): os mesmos dígitos em duas cooperativas
  podem ser contas de luz diferentes. Índice simples (não `EXCLUDE … DEFERRABLE`: a violação
  estouraria no `commit`, longe de quem gravou).
* **A trava no ORM** (`_gz_conferir_um_titular`), ANTES do INSERT/UPDATE, conferindo o valor que
  VAI ficar: a frase é NEUTRA (nunca diz de quem é a UC nem de qual família); religar um titular
  ("readesão") tem frase própria.
* **S5:** a UC e o número de um vínculo de cooperativa COM HISTÓRICO só mudam pelo caminho de
  sistema do aditivo (`gz_transferencia`, `aditivo._gz_aditivo_trocar_uc`: a família inteira de uma
  vez, com termo). Fora dele: "use Editar contrato (troca da conta de luz)".
* **O legado** (`gz_uc_legado`): a pré-migração 19.0.85.6.0 marca TODAS as linhas de cada UC que já
  tinha mais de um titular ativo no mesmo convênio (sem escolher ninguém); o índice as ignora; a
  lista "UC com mais de um titular" (Configurações › Convênios) é a lista de trabalho; o
  administrador recebe uma atividade por convênio (`end-migrate`); a marca sai sozinha
  (`_gz_uc_legado_revisar`) quando o grupo deixa de duplicar.
* **Uma leitura só** de "UC ocupada" (`_gz_uc_ocupantes`): o aditivo (`gz_uc_em_outra_familia`) e o
  balcão (`gz.recepcao.editar._gz_uc_ocupada`) chamam esta.
"""
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA, gz_marca
from .uc import so_digitos, uc_chave

_logger = logging.getLogger(__name__)

#: a recusa — neutra: nunca diz de quem é a UC nem de qual família
TEXTO_UC_OCUPADA = (
    "Esta UC já tem um titular ativo neste convênio. Se a pessoa anterior se mudou (casa alugada, "
    "por exemplo), ela precisa cancelar o contrato dela para liberar a UC; se a família é a mesma, "
    "o gestor transfere a titularidade. Fale com o gestor.")
TEXTO_UC_OCUPADA_READESAO = (
    "A readesão não pode religar este titular: a UC já tem outro titular ativo neste convênio. O "
    "gestor transfere ou cancela o titular atual antes. Fale com o gestor.")
#: D11: em OUTRO convênio, só o alerta (não bloqueia)
TEXTO_UC_ALERTA = ("A mesma UC tem titular ativo em outro convênio. Confira se é a mesma conta de "
                   "luz.")
#: S5: a UC/número de um vínculo com histórico não muda pela ficha, pela lista nem por RPC
TEXTO_UC_SO_ADITIVO = (
    "A UC de um contrato não muda pela ficha. Use \"Editar contrato\" na Gestão de Contratos "
    "(troca da conta de luz): a família inteira passa para a UC nova, com o termo aditivo "
    "assinado.")
TEXTO_LEGADO_SO_SISTEMA = "A marca de UC com mais de um titular é só do sistema."
#: os campos que mudam a chave ou a participação no índice
CAMPOS_DA_REGRA = {"ativo", "tipo_titularidade", "numero_identificacao", "uc_id", "convenio_id",
                   "gz_uc_legado"}
#: o resumo da atividade do administrador (também a chave para não duplicar)
RESUMO_ATIVIDADE_LEGADO = "UC com mais de um titular: resolver"


class PacienteConvenioUmTitular(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_uc_chave = fields.Char(
        "Chave da UC", compute="_compute_gz_uc_chave", store=True, index=True, readonly=True,
        help="Os dígitos da UC sem os zeros à esquerda (0996.091-30 = 996.091-30). Só nos "
             "convênios por UC (cooperativa). É por ela que a regra \"um titular por UC\" e a "
             "remessa casam.")
    gz_uc_legado = fields.Boolean(
        "UC com mais de um titular (legado)", readonly=True, copy=False, index=True,
        help="Esta UC já tinha mais de um titular ativo neste convênio quando a regra \"um "
             "titular por UC\" entrou. O sistema não escolhe quem fica: o gestor resolve (cancela, "
             "transfere ou corrige a UC) e a marca sai sozinha quando sobrar um titular.")
    gz_uc_alerta = fields.Char(
        "Alerta da UC", compute="_compute_gz_uc_alerta",
        help="A mesma UC (pelos dígitos) tem titular ativo em OUTRO convênio. Não bloqueia: em "
             "duas cooperativas, os mesmos dígitos podem ser contas diferentes. Confira.")

    _gz_um_titular_por_uc = models.UniqueIndex(
        "(convenio_id, gz_uc_chave) WHERE ativo AND tipo_titularidade = 'titular' "
        "AND gz_uc_chave IS NOT NULL AND gz_uc_legado IS NOT TRUE",
        "Esta UC já tem um titular ativo neste convênio. Fale com o gestor.")

    # ── a chave ───────────────────────────────────────────────────────
    @api.depends("uc_id.numero_digitos", "uc_id.numero", "numero_identificacao",
                 "convenio_is_cooperativa")
    def _compute_gz_uc_chave(self):
        for vinculo in self:
            vinculo.gz_uc_chave = self._gz_chave_de(
                vinculo.convenio_id, vinculo.uc_id, vinculo.numero_identificacao)

    @api.model
    def _gz_chave_de(self, convenio, uc, numero):
        """A chave que o vínculo TERÁ com estes valores (a mesma conta do compute e da
        pré-migração)."""
        if not convenio or not convenio.sudo().is_cooperativa:
            return False
        uc = uc.sudo()
        return uc_chave(uc.numero_digitos or uc.numero or numero) or False

    def _compute_gz_uc_alerta(self):
        alvos = self.filtered(lambda v: v.gz_uc_chave and v.ativo
                              and v.tipo_titularidade == "titular")
        convenios_da_chave = {}
        if alvos:
            self.flush_model(["gz_uc_chave", "ativo", "tipo_titularidade", "convenio_id"])
            self.env.cr.execute(SQL(
                """SELECT gz_uc_chave, array_agg(DISTINCT convenio_id) FROM %s
                    WHERE ativo AND tipo_titularidade = 'titular' AND gz_uc_chave IN %s
                    GROUP BY gz_uc_chave""",
                SQL.identifier(self._table), tuple(set(alvos.mapped("gz_uc_chave")))))
            convenios_da_chave = dict(self.env.cr.fetchall())
        for vinculo in self:
            outros = set(convenios_da_chave.get(vinculo.gz_uc_chave) or ()) - {
                vinculo.convenio_id.id}
            vinculo.gz_uc_alerta = _(TEXTO_UC_ALERTA) if (
                vinculo in alvos and outros) else False

    # ── a trava, antes de gravar ──────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        if not (gz_marca(self.env, "gz_uc_legado") or self.env.is_superuser()):
            for vals in vals_list:
                if vals.get("gz_uc_legado"):
                    raise UserError(_(TEXTO_LEGADO_SO_SISTEMA))
        padrao = self.default_get(["ativo", "tipo_titularidade"])
        Partner, UC = self.env["res.partner"], self.env["gz.clinica.uc"]
        alvos = []
        for vals in vals_list:
            ativo = vals.get("ativo", padrao.get("ativo", True))
            tipo = vals.get("tipo_titularidade", padrao.get("tipo_titularidade"))
            if not (ativo and tipo == "titular"):
                continue
            convenio = Partner.browse(vals.get("convenio_id") or [])
            chave = self._gz_chave_de(convenio, UC.browse(vals.get("uc_id") or []),
                                      vals.get("numero_identificacao"))
            if chave:
                alvos.append((convenio.id, chave, None, bool(vals.get("gz_uc_legado")),
                              self._gz_volta_de_quem_saiu(vals.get("paciente_id"), convenio.id)))
        self._gz_conferir_um_titular(alvos)
        registros = super().create(vals_list)
        registros._gz_uc_alerta_registrar()
        return registros

    def write(self, vals):
        if "gz_uc_legado" in vals and not gz_marca(self.env, "gz_uc_legado"):
            raise UserError(_(TEXTO_LEGADO_SO_SISTEMA))
        if not CAMPOS_DA_REGRA & set(vals):
            return super().write(vals)
        self._gz_conferir_uc_so_pelo_aditivo(vals)
        Partner, UC = self.env["res.partner"], self.env["gz.clinica.uc"]
        alvos, antes, ja_titulares = [], set(), set()
        for vinculo in self.sudo():
            if vinculo.gz_uc_chave:
                antes.add((vinculo.convenio_id.id, vinculo.gz_uc_chave))
                if vinculo.ativo and vinculo.tipo_titularidade == "titular":
                    ja_titulares.add((vinculo.id, vinculo.gz_uc_chave))
            ativo = vals["ativo"] if "ativo" in vals else vinculo.ativo
            tipo = vals["tipo_titularidade"] if "tipo_titularidade" in vals \
                else vinculo.tipo_titularidade
            legado = vals["gz_uc_legado"] if "gz_uc_legado" in vals else vinculo.gz_uc_legado
            if not (ativo and tipo == "titular"):
                continue
            convenio = Partner.browse(vals["convenio_id"]) if "convenio_id" in vals \
                else vinculo.convenio_id
            uc = UC.browse(vals["uc_id"] or []) if "uc_id" in vals else vinculo.uc_id
            numero = vals["numero_identificacao"] if "numero_identificacao" in vals \
                else vinculo.numero_identificacao
            chave = self._gz_chave_de(convenio, uc, numero)
            if chave:
                readesao = bool(vals.get("ativo")) and not vinculo.ativo \
                    and not vinculo.aguardando_aprovacao \
                    and not gz_marca(self.env, "gz_adesao_nova")
                alvos.append((convenio.id, chave, vinculo.id, legado, readesao))
        self._gz_conferir_um_titular(alvos)
        resultado = super().write(vals)
        depois = {(v.convenio_id.id, v.gz_uc_chave) for v in self.sudo() if v.gz_uc_chave}
        self._gz_uc_legado_revisar(antes | depois)
        self.filtered(lambda v: (v.id, v.gz_uc_chave) not in ja_titulares)._gz_uc_alerta_registrar()
        return resultado

    def _gz_conferir_uc_so_pelo_aditivo(self, vals):
        """S5: a UC (`uc_id`) e o número de um vínculo de cooperativa COM HISTÓRICO não mudam pela
        ficha, pela lista, pela solicitação do portal nem por RPC — só pelo caminho de sistema do
        aditivo (`gz_transferencia`, a família inteira de uma vez). Livre: a linha que MUDA DE
        FAMÍLIA na mesma gravação (`titular_id`, as regras de família do `vinculo_contrato.py`) —
        ela leva a UC da família nova."""
        if not {"uc_id", "numero_identificacao"} & set(vals) \
                or gz_marca(self.env, "gz_transferencia"):
            return
        for vinculo in self.sudo():
            if not (vinculo.evento_ids and vinculo.convenio_is_cooperativa):
                continue
            if "titular_id" in vals and (vals["titular_id"] or False) != vinculo.titular_id.id:
                continue
            muda_uc = "uc_id" in vals and (vals["uc_id"] or False) != vinculo.uc_id.id
            muda_numero = "numero_identificacao" in vals and (
                vals["numero_identificacao"] or "") != (vinculo.numero_identificacao or "")
            if muda_uc or muda_numero:
                raise UserError(_(TEXTO_UC_SO_ADITIVO))

    @api.model
    def _gz_volta_de_quem_saiu(self, paciente_id, convenio_id):
        """O titular novo é a mesma pessoa que já foi titular neste convênio (readesão por linha
        nova)? Só escolhe a frase da recusa."""
        if not paciente_id or not convenio_id:
            return False
        return bool(self.sudo().search_count([
            ("paciente_id", "=", paciente_id), ("convenio_id", "=", convenio_id),
            ("tipo_titularidade", "=", "titular"), ("ativo", "=", False)], limit=1))

    @api.model
    def _gz_conferir_um_titular(self, alvos):
        """Recusa, ANTES de gravar, o titular ativo que ficaria numa UC que já tem outro titular
        ativo no MESMO convênio. `alvos`: [(convênio_id, chave, id do próprio ou None, legado,
        readesão?)]. Dois legados do mesmo grupo não se recusam (é o estado que o gestor resolve);
        um titular novo numa UC legado é recusado. Também dentro do lote (dois na mesma gravação).
        SQL que só conta (a regra multiempresa não esconde o ocupante de outra unidade)."""
        if not alvos:
            return
        self.flush_model(["gz_uc_chave", "ativo", "tipo_titularidade", "convenio_id",
                          "gz_uc_legado"])
        vistos = set()
        for convenio_id, chave, proprio, legado, readesao in alvos:
            texto = TEXTO_UC_OCUPADA_READESAO if readesao else TEXTO_UC_OCUPADA
            if (convenio_id, chave) in vistos:
                raise UserError(_(texto))
            vistos.add((convenio_id, chave))
            self.env.cr.execute(SQL(
                """SELECT gz_uc_legado FROM %s
                    WHERE convenio_id = %s AND gz_uc_chave = %s AND ativo
                      AND tipo_titularidade = 'titular' AND id != %s""",
                SQL.identifier(self._table), convenio_id, chave, proprio or 0))
            for (outro_legado,) in self.env.cr.fetchall():
                if legado and outro_legado:
                    continue
                raise UserError(_(texto))

    def _gz_uc_alerta_registrar(self):
        """D11: o titular que FICOU ativo numa UC que tem titular ativo em OUTRO convênio passa —
        e a ficha dele ganha a nota (a conferência não depende de alguém abrir a linha certa). Sem
        dizer de quem nem onde."""
        for vinculo in self.sudo().filtered(
                lambda v: v.ativo and v.tipo_titularidade == "titular" and v.gz_uc_chave):
            if vinculo.gz_uc_alerta:
                vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
                    body=Markup("<p>⚠️ %s (%s)</p>") % (vinculo.gz_uc_alerta,
                                                        vinculo.convenio_id.display_name),
                    subtype_xmlid="mail.mt_note")

    # ── a leitura única de "UC ocupada" (aditivo e balcão chamam) ──────
    @api.private
    @api.model
    def _gz_uc_ocupantes(self, convenio, numero, cpf_dono=None, paciente=None,
                         incluir_aguardando=False):
        """Os TITULARES ATIVOS (com `incluir_aguardando`, também os que aguardam a aprovação do
        autoatendimento) da UC `numero` NESTE convênio que não são a pessoa de quem pede (pelo
        `paciente` ou pelos dígitos do `cpf_dono`). D11: outro convênio não conta aqui (é o alerta,
        `_gz_uc_alerta_de`). SQL que só conta; devolve os vínculos em `sudo` — quem chama diz só
        sim/não, nunca quem é."""
        chave = self._gz_chave_de(convenio, self.env["gz.clinica.uc"], numero)
        if not chave:
            return self.sudo().browse()
        self.flush_model(["gz_uc_chave", "ativo", "tipo_titularidade", "convenio_id",
                          "paciente_id", "aguardando_aprovacao"])
        self.env.cr.execute(SQL(
            """SELECT v.id, p.vat FROM %s v JOIN res_partner p ON p.id = v.paciente_id
                WHERE v.convenio_id = %s AND v.gz_uc_chave = %s
                  AND v.tipo_titularidade = 'titular'
                  AND (v.ativo OR (%s AND v.aguardando_aprovacao))
                  AND v.paciente_id != %s""",
            SQL.identifier(self._table), convenio.id, chave, bool(incluir_aguardando),
            paciente.id if paciente else 0))
        cpf = so_digitos(cpf_dono)
        ids = [vid for vid, vat in self.env.cr.fetchall()
               if not (cpf and so_digitos(vat) == cpf)]
        return self.sudo().browse(ids)

    @api.private
    @api.model
    def _gz_uc_ocupada(self, convenio, numero, cpf_dono=None):
        """A UC `numero` já tem titular ativo NESTE convênio (de outra pessoa)? Só sim/não."""
        return bool(self._gz_uc_ocupantes(convenio, numero, cpf_dono=cpf_dono))

    @api.private
    @api.model
    def _gz_uc_alerta_de(self, convenio, numero, cpf_dono=None):
        """D11: o texto do alerta quando a UC `numero` tem titular ativo de OUTRA pessoa em OUTRO
        convênio (cooperativa); senão False. Não bloqueia nada."""
        chave = self._gz_chave_de(convenio, self.env["gz.clinica.uc"], numero)
        if not chave:
            return False
        self.flush_model(["gz_uc_chave", "ativo", "tipo_titularidade", "convenio_id"])
        self.env.cr.execute(SQL(
            """SELECT p.vat FROM %s v JOIN res_partner p ON p.id = v.paciente_id
                WHERE v.convenio_id != %s AND v.gz_uc_chave = %s AND v.ativo
                  AND v.tipo_titularidade = 'titular'""",
            SQL.identifier(self._table), convenio.id, chave))
        cpf = so_digitos(cpf_dono)
        outros = [vat for (vat,) in self.env.cr.fetchall() if not (cpf and so_digitos(vat) == cpf)]
        return _(TEXTO_UC_ALERTA) if outros else False

    # ── o legado ──────────────────────────────────────────────────────
    @api.model
    def _gz_uc_legado_revisar(self, chaves):
        """Desmarca o legado dos grupos (convênio, chave) que deixaram de duplicar: com um titular
        ativo só (ou nenhum), a regra volta a valer para eles pelo índice."""
        chaves = {(c, k) for c, k in chaves if c and k}
        if not chaves:
            return
        Vinc = self.sudo().with_context(gz_uc_legado=MARCA)
        for convenio_id, chave in chaves:
            legados = Vinc.search([("convenio_id", "=", convenio_id), ("gz_uc_chave", "=", chave),
                                   ("gz_uc_legado", "=", True)])
            if not legados:
                continue
            titulares = Vinc.search_count([
                ("convenio_id", "=", convenio_id), ("gz_uc_chave", "=", chave),
                ("ativo", "=", True), ("tipo_titularidade", "=", "titular")])
            if titulares <= 1:
                super(PacienteConvenioUmTitular, legados).write({"gz_uc_legado": False})

    @api.model
    def _gz_uc_legado_marcar(self):
        """Marca (pela chave já gravada) TODAS as linhas de titular ativo das UCs que têm mais de um
        titular ativo no mesmo convênio. Devolve os vínculos marcados. A pré-migração faz o mesmo em
        SQL antes de o índice nascer; isto é a mesma regra, para conferir e testar."""
        self.flush_model(["gz_uc_chave", "ativo", "tipo_titularidade", "convenio_id"])
        self.env.cr.execute(SQL(
            """SELECT array_agg(id) FROM %s
                WHERE ativo AND tipo_titularidade = 'titular' AND gz_uc_chave IS NOT NULL
                GROUP BY convenio_id, gz_uc_chave HAVING count(*) > 1""",
            SQL.identifier(self._table)))
        ids = [i for (grupo,) in self.env.cr.fetchall() for i in grupo]
        vinculos = self.sudo().browse(ids)
        if vinculos:
            super(PacienteConvenioUmTitular,
                  vinculos.with_context(gz_uc_legado=MARCA)).write({"gz_uc_legado": True})
        return vinculos

    @api.model
    def _gz_uc_legado_avisar(self):
        """Uma tarefa do gestor por convênio com UC de mais de um titular (a lista de trabalho).
        Não duplica: o convênio que já tem a atividade aberta não ganha outra.

        Obra 2811 (F2.1/F2.2, ENG-3/ENG-4): o tipo da caixa "Para o gestor" (`TIPO_GESTOR`) e quem
        recebe pela regra única da unidade do convênio (`res.company._gz_contato_responsaveis`) —
        antes, "To-Do" fixo ao `base.user_admin`."""
        legados = self.sudo().search([("gz_uc_legado", "=", True), ("ativo", "=", True)])
        resumo = _(RESUMO_ATIVIDADE_LEGADO)
        Atividade = self.env["mail.activity"].sudo()
        feitas = Atividade.browse()
        for convenio in legados.convenio_id:
            do_convenio = legados.filtered(lambda v, c=convenio: v.convenio_id == c)
            if Atividade.search_count([("res_model", "=", "res.partner"),
                                       ("res_id", "=", convenio.id), ("summary", "=", resumo)]):
                continue
            chaves = sorted(set(do_convenio.mapped("gz_uc_chave")))
            nota = Markup("%s<br/>%s") % (
                _("%(n)s UC(s) deste convênio têm mais de um titular ativo (%(v)s vínculos). O "
                  "sistema não escolheu ninguém: cancele, transfira ou corrija a UC. A lista está "
                  "em Configurações › Convênios › UC com mais de um titular.")
                % {"n": len(chaves), "v": len(do_convenio)},
                escape(", ".join(chaves)))
            unidade = convenio.convenio_company_id or self.env.company
            for responsavel in unidade._gz_contato_responsaveis():
                feitas |= convenio.sudo().activity_schedule(
                    TIPO_GESTOR, summary=resumo, note=nota, user_id=responsavel.id)
        return feitas
