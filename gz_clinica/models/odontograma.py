# -*- coding: utf-8 -*-
"""
Odontograma — mapa gráfico da condição dentária do paciente.

Notação FDI (padrão internacional adotado pelo CFO):
  Permanente: 18-11 | 21-28 (superior), 48-41 | 31-38 (inferior)
  Decíduo:    55-51 | 61-65 (superior), 85-81 | 71-75 (inferior)

Cada dente tem 5 faces registráveis. O odontograma é vinculado à
CONSULTA (não ao paciente) para preservar a evolução ao longo do
tempo — o mapa de hoje não apaga o de 6 meses atrás.
"""
from odoo import _, api, fields, models
from markupsafe import Markup
from odoo.exceptions import UserError

from .gz_rastro import registrar_na_ficha


# ── Numeração FDI ──
DENTES_PERMANENTES = {
    "sup_dir": [18, 17, 16, 15, 14, 13, 12, 11],
    "sup_esq": [21, 22, 23, 24, 25, 26, 27, 28],
    "inf_esq": [31, 32, 33, 34, 35, 36, 37, 38],
    "inf_dir": [48, 47, 46, 45, 44, 43, 42, 41],
}
DENTES_DECIDUOS = {
    "sup_dir": [55, 54, 53, 52, 51],
    "sup_esq": [61, 62, 63, 64, 65],
    "inf_esq": [71, 72, 73, 74, 75],
    "inf_dir": [85, 84, 83, 82, 81],
}

# Cores por condição — usadas no mapa visual
CORES_CONDICAO = {
    "higido":      "#ffffff",
    "cariado":     "#e53e3e",
    "restaurado":  "#3182ce",
    "ausente":     "#a0aec0",
    "extrair":     "#dd6b20",
    "canal":       "#805ad5",
    "coroa":       "#d69e2e",
    "implante":    "#38a169",
    "fraturado":   "#c53030",
    "protese":     "#0987a0",
}

NOMES_CONDICAO = {
    "higido":     "Hígido",
    "cariado":    "Cariado",
    "restaurado": "Restaurado",
    "ausente":    "Ausente",
    "extrair":    "Extração indicada",
    "canal":      "Tratamento de canal",
    "coroa":      "Coroa",
    "implante":   "Implante",
    "fraturado":  "Fraturado",
    "protese":    "Prótese",
}


class Odontograma(models.Model):
    _name = "gz.clinica.odontograma"
    _description = "Odontograma"
    _inherit = ["mail.thread"]
    _order = "data desc"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta",
        required=True, ondelete="cascade", index=True, help="Consulta em que o odontograma foi feito.")
    paciente_id = fields.Many2one(
        related="consulta_id.paciente_id", string="Paciente", store=True,
    )
    profissional_id = fields.Many2one(
        related="consulta_id.profissional_id", string="Dentista", store=True,
    )
    company_id = fields.Many2one(
        related="consulta_id.company_id", string="Filial", store=True,
    )
    data = fields.Datetime("Data do Exame", default=fields.Datetime.now, tracking=True, help="Data do exame odontológico.")

    denticao = fields.Selection(
        [("permanente", "Permanente (32 dentes)"),
         ("decidua", "Decídua / Infantil (20 dentes)"),
         ("mista", "Mista (permanente + decídua)")],
        string="Dentição", default="permanente", required=True, tracking=True, help="Permanente, decídua (de leite) ou mista.")

    dente_ids = fields.One2many(
        "gz.clinica.odontograma.dente", "odontograma_id", string="Dentes", help="Situação de cada dente, pela numeração FDI.")

    observacoes = fields.Text("Observações Gerais", tracking=True, help="Observações gerais do exame.")

    # ── Mapa visual (SVG renderizado) ──
    mapa_visual = fields.Html(
        "Mapa Dentário", compute="_compute_mapa_visual", sanitize=False, help="Desenho da arcada com as condições de cada dente.")

    # ── Indicadores ──
    total_cariados = fields.Integer(compute="_compute_indicadores", store=True, help="Dentes com cárie.")
    total_restaurados = fields.Integer(compute="_compute_indicadores", store=True, help="Dentes restaurados.")
    total_ausentes = fields.Integer(compute="_compute_indicadores", store=True, help="Dentes ausentes.")
    indice_cpod = fields.Integer(
        "CPO-D", compute="_compute_indicadores", store=True,
        help="Índice CPO-D: soma de dentes Cariados + Perdidos (ausentes) "
             "+ Obturados (restaurados). Indicador epidemiológico padrão "
             "da OMS para saúde bucal.",
    )

    @api.depends("dente_ids", "dente_ids.condicao")
    def _compute_indicadores(self):
        for rec in self:
            cariados = len(rec.dente_ids.filtered(lambda d: d.condicao == "cariado"))
            restaurados = len(rec.dente_ids.filtered(
                lambda d: d.condicao in ("restaurado", "canal", "coroa")
            ))
            ausentes = len(rec.dente_ids.filtered(
                lambda d: d.condicao in ("ausente", "extrair")
            ))
            rec.total_cariados = cariados
            rec.total_restaurados = restaurados
            rec.total_ausentes = ausentes
            rec.indice_cpod = cariados + restaurados + ausentes

    def _render_arcada(self, numeros, titulo):
        """Gera o HTML de uma arcada (linha de dentes)."""
        mapa_dentes = {d.numero: d for d in self.dente_ids}
        celulas = []
        for num in numeros:
            dente = mapa_dentes.get(num)
            cond = dente.condicao if dente else "higido"
            cor = CORES_CONDICAO.get(cond, "#ffffff")
            nome_cond = NOMES_CONDICAO.get(cond, cond)
            # Faces afetadas (mostradas como pontinhos)
            faces = ""
            if dente:
                marcas = []
                if dente.face_vestibular:
                    marcas.append("V")
                if dente.face_lingual:
                    marcas.append("L")
                if dente.face_mesial:
                    marcas.append("M")
                if dente.face_distal:
                    marcas.append("D")
                if dente.face_oclusal:
                    marcas.append("O")
                if marcas:
                    faces = (
                        "<div style='font-size:8px;color:#c53030;"
                        "font-weight:700;line-height:1'>"
                        + "".join(marcas) + "</div>"
                    )
            celulas.append(
                f"<td style='text-align:center;padding:2px'>"
                f"<div title='Dente {num} — {nome_cond}' "
                f"style='width:34px;height:34px;border:2px solid #4a5568;"
                f"border-radius:6px;background:{cor};display:flex;"
                f"flex-direction:column;align-items:center;"
                f"justify-content:center;margin:0 auto'>"
                f"<div style='font-size:10px;font-weight:800;"
                f"color:{'#ffffff' if cond not in ('higido',) else '#2d3748'}'>"
                f"{num}</div>{faces}</div></td>"
            )
        return (
            f"<div style='font-size:11px;font-weight:700;color:#4a5568;"
            f"margin:6px 0 2px'>{titulo}</div>"
            f"<table style='border-collapse:collapse'><tr>"
            + "".join(celulas) + "</tr></table>"
        )

    @api.depends("dente_ids", "dente_ids.condicao", "dente_ids.face_vestibular",
                 "dente_ids.face_lingual", "dente_ids.face_mesial",
                 "dente_ids.face_distal", "dente_ids.face_oclusal", "denticao")
    def _compute_mapa_visual(self):
        for rec in self:
            if not rec.dente_ids:
                rec.mapa_visual = (
                    "<div style='padding:20px;text-align:center;color:#718096'>"
                    "Clique em <b>Gerar Odontograma</b> para criar o mapa "
                    "dentário.</div>"
                )
                continue

            numeros_existentes = set(rec.dente_ids.mapped("numero"))
            blocos = []

            # Permanentes
            perm_sup = [
                n for n in DENTES_PERMANENTES["sup_dir"] + DENTES_PERMANENTES["sup_esq"]
                if n in numeros_existentes
            ]
            perm_inf = [
                n for n in DENTES_PERMANENTES["inf_dir"] + DENTES_PERMANENTES["inf_esq"]
                if n in numeros_existentes
            ]
            if perm_sup:
                blocos.append(rec._render_arcada(perm_sup, "Arcada Superior — Permanente"))
            if perm_inf:
                blocos.append(rec._render_arcada(perm_inf, "Arcada Inferior — Permanente"))

            # Decíduos
            dec_sup = [
                n for n in DENTES_DECIDUOS["sup_dir"] + DENTES_DECIDUOS["sup_esq"]
                if n in numeros_existentes
            ]
            dec_inf = [
                n for n in DENTES_DECIDUOS["inf_dir"] + DENTES_DECIDUOS["inf_esq"]
                if n in numeros_existentes
            ]
            if dec_sup:
                blocos.append(rec._render_arcada(dec_sup, "Arcada Superior — Decídua"))
            if dec_inf:
                blocos.append(rec._render_arcada(dec_inf, "Arcada Inferior — Decídua"))

            # Legenda
            legenda_itens = "".join(
                f"<span style='display:inline-block;margin:2px 8px 2px 0;"
                f"font-size:11px'><span style='display:inline-block;width:12px;"
                f"height:12px;background:{cor};border:1px solid #4a5568;"
                f"border-radius:3px;vertical-align:middle;margin-right:3px'>"
                f"</span>{NOMES_CONDICAO[cond]}</span>"
                for cond, cor in CORES_CONDICAO.items()
            )
            legenda = (
                "<div style='margin-top:12px;padding-top:8px;"
                "border-top:1px solid #e2e8f0'>"
                f"{legenda_itens}"
                "<div style='font-size:10px;color:#718096;margin-top:6px'>"
                "Letras no dente = faces afetadas: "
                "<b>V</b>estibular, <b>L</b>ingual/Palatina, "
                "<b>M</b>esial, <b>D</b>istal, <b>O</b>clusal"
                "</div></div>"
            )

            rec.mapa_visual = (
                "<div style='background:#f7fafc;padding:12px;border-radius:8px'>"
                + "".join(blocos) + legenda + "</div>"
            )

    # ══════════════════════════════════════════════════════════
    # Ações
    # ══════════════════════════════════════════════════════════

    def action_gerar_dentes(self):
        """Cria os registros de dente conforme a dentição escolhida.
        Não duplica: só cria os que ainda não existem."""
        for rec in self:
            existentes = set(rec.dente_ids.mapped("numero"))
            numeros = []

            if rec.denticao in ("permanente", "mista"):
                for grupo in DENTES_PERMANENTES.values():
                    numeros.extend(grupo)
            if rec.denticao in ("decidua", "mista"):
                for grupo in DENTES_DECIDUOS.values():
                    numeros.extend(grupo)

            novos = [
                {"odontograma_id": rec.id, "numero": n, "condicao": "higido"}
                for n in sorted(numeros) if n not in existentes
            ]
            if novos:
                self.env["gz.clinica.odontograma.dente"].create(novos)

    def action_copiar_ultimo(self):
        """Copia o odontograma mais recente do mesmo paciente — evita
        redigitar tudo em consultas de retorno. O dentista revisa e
        ajusta só o que mudou."""
        self.ensure_one()
        anterior = self.search([
            ("paciente_id", "=", self.paciente_id.id),
            ("id", "!=", self.id),
            ("dente_ids", "!=", False),
        ], order="data desc", limit=1)

        if not anterior:
            raise UserError(_(
                "Não há odontograma anterior registrado para este paciente."
            ))

        self.dente_ids.unlink()
        self.denticao = anterior.denticao
        novos = []
        for d in anterior.dente_ids:
            novos.append({
                "odontograma_id": self.id,
                "numero": d.numero,
                "condicao": d.condicao,
                "face_vestibular": d.face_vestibular,
                "face_lingual": d.face_lingual,
                "face_mesial": d.face_mesial,
                "face_distal": d.face_distal,
                "face_oclusal": d.face_oclusal,
                "material": d.material,
                "observacao": d.observacao,
            })
        self.env["gz.clinica.odontograma.dente"].create(novos)
        self.message_post(
            body=Markup(_(
                "📋 Odontograma copiado do exame de %s — revise e "
                "atualize o que mudou.",
                anterior.data.strftime("%d/%m/%Y") if anterior.data else "—",
            )),
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )

    def unlink(self):
        """Odontograma é registro clínico — não pode ser deletado se a
        consulta já foi finalizada (imutabilidade CFO/CFM)."""
        for rec in self:
            if rec.consulta_id.estado == "finalizada":
                raise UserError(_(
                    "Não é possível excluir o odontograma de uma consulta "
                    "já finalizada — o registro é parte do prontuário."
                ))
        return super().unlink()

    def action_criar_plano(self):
        """Cria um plano de tratamento já populado com os dentes que
        precisam de intervenção — o dentista só informa os valores."""
        self.ensure_one()
        plano = self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": self.paciente_id.id,
            "consulta_id": self.consulta_id.id,
            "profissional_id": self.profissional_id.id,
            "odontograma_id": self.id,
            "company_id": self.company_id.id,
        })
        # Popular automaticamente — se não houver dente com problema,
        # o plano fica vazio pro dentista preencher manualmente.
        try:
            plano.action_gerar_do_odontograma()
        except UserError:
            pass
        return {
            "type": "ir.actions.act_window",
            "name": _("Plano de Tratamento"),
            "res_model": "gz.clinica.plano.tratamento",
            "res_id": plano.id,
            "view_mode": "form",
            "target": "current",
        }


class OdontogramaDente(models.Model):
    _name = "gz.clinica.odontograma.dente"
    _description = "Dente do Odontograma"
    _order = "numero"
    _rec_name = "numero"

    odontograma_id = fields.Many2one(
        "gz.clinica.odontograma", required=True, ondelete="cascade", index=True,
    )
    numero = fields.Integer("Dente (FDI)", required=True, help="Número do dente na notação FDI (ex.: 46 = primeiro molar inferior direito).")
    nome_dente = fields.Char(
        "Descrição", compute="_compute_nome_dente", store=True, help="Nome do dente, pelo número.")

    condicao = fields.Selection(
        [(k, v) for k, v in NOMES_CONDICAO.items()],
        string="Condição", default="higido", required=True, help="Condição do dente (cárie, restaurado, ausente...).")

    # ── Faces afetadas (notação odontológica padrão) ──
    face_vestibular = fields.Boolean("V", help="Face Vestibular (externa)")
    face_lingual = fields.Boolean("L/P", help="Face Lingual ou Palatina (interna)")
    face_mesial = fields.Boolean("M", help="Face Mesial (voltada à linha média)")
    face_distal = fields.Boolean("D", help="Face Distal (voltada ao fundo)")
    face_oclusal = fields.Boolean("O/I", help="Face Oclusal ou Incisal (mastigatória)")

    material = fields.Selection(
        [("resina", "Resina composta"), ("amalgama", "Amálgama"),
         ("ceramica", "Cerâmica"), ("ionomero", "Ionômero de vidro"),
         ("metal", "Metálica"), ("provisorio", "Provisório")],
        string="Material",
        help="Material da restauração/prótese existente ou indicada.",
    )
    observacao = fields.Char("Observação", help="Detalhe do dente, como a face afetada.")

    @api.depends("numero")
    def _compute_nome_dente(self):
        """Traduz a numeração FDI para o nome anatômico do dente."""
        nomes_posicao = {
            1: "Incisivo central", 2: "Incisivo lateral", 3: "Canino",
            4: "1º Pré-molar", 5: "2º Pré-molar",
            6: "1º Molar", 7: "2º Molar", 8: "3º Molar (siso)",
        }
        nomes_posicao_dec = {
            1: "Incisivo central", 2: "Incisivo lateral", 3: "Canino",
            4: "1º Molar", 5: "2º Molar",
        }
        quadrantes = {
            1: "sup. dir.", 2: "sup. esq.", 3: "inf. esq.", 4: "inf. dir.",
            5: "sup. dir.", 6: "sup. esq.", 7: "inf. esq.", 8: "inf. dir.",
        }
        for rec in self:
            if not rec.numero:
                rec.nome_dente = ""
                continue
            quad = rec.numero // 10
            pos = rec.numero % 10
            eh_deciduo = quad >= 5
            tabela = nomes_posicao_dec if eh_deciduo else nomes_posicao
            nome = tabela.get(pos, "")
            lado = quadrantes.get(quad, "")
            sufixo = " (decíduo)" if eh_deciduo else ""
            rec.nome_dente = f"{nome} {lado}{sufixo}".strip()

    _numero_uniq = models.Constraint(
        "unique(odontograma_id, numero)",
        "Este dente já está registrado neste odontograma.",
    )

    def write(self, vals):
        """Registra alterações nos dentes no chatter do odontograma e do
        paciente — CONSOLIDADO: um único post por odontograma por save,
        listando todos os dentes alterados (evita transformar o chatter
        do paciente numa timeline infinita de 1 post por dente)."""
        campos_rastreados = {"condicao", "face_vestibular", "face_lingual",
                             "face_mesial", "face_distal", "face_oclusal",
                             "material", "observacao"}
        mudou = campos_rastreados & set(vals.keys())
        registros_pre = {}
        if mudou:
            for rec in self:
                faces_old = []
                if rec.face_vestibular: faces_old.append("V")
                if rec.face_lingual: faces_old.append("L")
                if rec.face_mesial: faces_old.append("M")
                if rec.face_distal: faces_old.append("D")
                if rec.face_oclusal: faces_old.append("O")
                registros_pre[rec.id] = {
                    "numero": rec.numero,
                    "nome": rec.nome_dente or str(rec.numero),
                    "condicao_old": rec.condicao,
                    "material_old": rec.material,
                    "faces_old": "".join(faces_old),
                    "obs_old": rec.observacao or "",
                }

        result = super().write(vals)

        if mudou and registros_pre:
            cond_map = dict(self._fields["condicao"].selection)
            mat_map = dict(self._fields["material"].selection) if "material" in self._fields else {}

            # Agrupar linhas de alteração POR ODONTOGRAMA
            por_odontograma = {}
            for rec in self:
                pre = registros_pre.get(rec.id)
                if not pre:
                    continue
                alteracoes = []
                c_old = cond_map.get(pre["condicao_old"], pre["condicao_old"] or "—")
                c_new = cond_map.get(rec.condicao, rec.condicao or "—")
                if c_old != c_new:
                    alteracoes.append(f"{c_old} → {c_new}")
                faces_new = []
                if rec.face_vestibular: faces_new.append("V")
                if rec.face_lingual: faces_new.append("L")
                if rec.face_mesial: faces_new.append("M")
                if rec.face_distal: faces_new.append("D")
                if rec.face_oclusal: faces_new.append("O")
                f_str = "".join(faces_new)
                if pre["faces_old"] != f_str:
                    alteracoes.append(f"faces {pre['faces_old'] or '—'} → {f_str or '—'}")
                m_old = mat_map.get(pre["material_old"], "") if pre["material_old"] else ""
                m_new = mat_map.get(rec.material, "") if rec.material else ""
                if m_old != m_new:
                    alteracoes.append(f"material {m_old or '—'} → {m_new or '—'}")
                obs_new = rec.observacao or ""
                if pre["obs_old"] != obs_new:
                    alteracoes.append(f"obs: {obs_new[:60]}")
                if not alteracoes:
                    continue
                linha = f"Dente {pre['numero']} ({pre['nome']}): " + "; ".join(alteracoes)
                por_odontograma.setdefault(rec.odontograma_id, []).append(linha)

            # Um post por odontograma + um no paciente
            for odonto, linhas in por_odontograma.items():
                if not odonto:
                    continue
                corpo = Markup(
                    "🦷 <b>Odontograma atualizado</b><br/>"
                    + "<br/>".join(linhas)
                )
                odonto.message_post(
                    body=corpo, message_type="comment",
                    subtype_xmlid="mail.mt_note",
                )
                if odonto.paciente_id:
                    consulta_name = odonto.consulta_id.name or "—"
                    # Sem exigir "Criação de contatos" do dentista (OBS-1, 2010b): o acesso
                    # conferido é o dos dentes que ele acabou de gravar.
                    registrar_na_ficha(self, odonto.paciente_id, corpo + Markup(
                        "<br/><small>Consulta: {}</small>").format(consulta_name))
        return result
