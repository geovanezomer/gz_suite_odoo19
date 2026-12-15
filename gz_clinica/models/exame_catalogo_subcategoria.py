# -*- coding: utf-8 -*-
"""Subcategoria, sinônimos e painéis no catálogo de exames (26/09/2026).

A subcategoria segue o SETOR do laboratório (o que o exame É), e não a
finalidade clínica (para que se pede) — essa é a categoria do PAINEL. A
mesma glicada serve a diabetes, check-up e risco cardiovascular; se a
classificação do exame herdasse a do painel, deixaria de caber nele.
"""
from odoo import api, fields, models

CATEGORIAS = [("laboratorial", "Laboratorial"), ("imagem", "Imagem"),
              ("outro", "Outro")]


class GzClinicaExameSubcategoria(models.Model):
    _name = "gz.clinica.exame.subcategoria"
    _description = "Subcategoria de exame"
    _order = "categoria, sequence, name"

    name = fields.Char("Subcategoria", required=True, translate=True)
    categoria = fields.Selection(
        CATEGORIAS, required=True, default="laboratorial",
        help="A categoria do exame à qual esta subcategoria pertence: o "
             "formulário do exame só oferece as da categoria escolhida.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    exame_count = fields.Integer(
        "Exames", compute="_compute_exame_count",
        help="Todos os exames da subcategoria, inclusive os desativados.")
    exame_ativos = fields.Integer(
        "Ativos", compute="_compute_exame_count",
        help="Os que aparecem na requisição. Exame novo nasce desativado "
             "até a clínica preencher o preço.")

    _name_unique = models.Constraint(
        "unique(name)", "Já existe uma subcategoria com este nome.")

    def _compute_exame_count(self):
        # Contava só os ATIVOS: Imagem e Outros apareciam com zero, porque
        # os exames de imagem nascem desativados até ganharem preço.
        total, ativos = {}, {}
        for sub, ativo, n in self.env["gz.clinica.exame.catalogo"].with_context(
                active_test=False)._read_group(
                [("subcategoria_id", "in", self.ids)],
                ["subcategoria_id", "active"], ["__count"]):
            total[sub.id] = total.get(sub.id, 0) + n
            if ativo:
                ativos[sub.id] = n
        for rec in self:
            rec.exame_count = total.get(rec.id, 0)
            rec.exame_ativos = ativos.get(rec.id, 0)


# Classificação dos exames de FÁBRICA, por identificador — nunca por
# palavra-chave no nome. Os casos em que o setor é discutível (papanicolau,
# espermograma, sexagem fetal) ficam FORA, para classificação manual.
SUBCATEGORIA = {
    "hematologia": ["hemograma_completo", "plaquetas", "reticulocitos", "vhs",
                    "eletroforese_de_hemoglobina", "tipagem_sanguinea"],
    "coagulacao": ["coagulograma", "tap", "kptt", "fibrinogenio",
                   "tempo_de_coagulacao", "tempo_de_sangramento",
                   "tempo_de_trombina", "d_dimero", "prova_do_laco"],
    "bioquimica": ["glicose", "hemoglobina_glicada_db",
                   "hemoglobina_glicada_urgente", "curva_de_tolerancia_a_glicose",
                   "colesterol_total", "colesterol_hdl", "colesterol_ldl",
                   "colesterol_vldl", "lipidograma", "lipoproteina_a",
                   "creatinina_serica", "creatinina_de_24h",
                   "creatinina_urinaria", "ureia", "acido_urico", "sodio",
                   "potassio", "calcio", "calcio_ionizado", "fosforo", "tgo",
                   "tgp", "gama_gt", "fosfatase_alcalina",
                   "bilirrubina_total_e_fracoes", "proteinas_totais_e_fracoes",
                   "eletroforese_de_proteina", "amilase", "lipase", "ldh",
                   "cpk", "ckmb", "troponina_i", "bnp", "acido_lacteo_lactato",
                   "microalbuminuria_isolada", "microalbuminuria_de_24h",
                   "proteina_urinaria", "proteina_urinaria_de_24h", "litio",
                   "teste_de_tolerancia_a_lactose"],
    "hormonios": ["tsh_db", "tsh_urgente", "t3_livre", "t3_total", "t4_livre",
                  "t4_total", "fsh", "lh", "estradiol", "estrona",
                  "progesterona", "testosterona_livre", "testosterona_total",
                  "dht_di_hidrotestosterona", "cortisol", "insulina",
                  "igf_1_somatomedina", "pth_paratormonio", "prolactina",
                  "hormonio_antimulleriano", "beta_hcg_qualitativo",
                  "beta_hcg_quantitativo_db", "beta_hcg_quantitativo_urgente"],
    "vitaminas": ["vitamina_b12", "vitamina_c", "vitamina_d", "vitamina_e",
                  "acido_folico", "zinco", "selenio", "ferro", "ferritina",
                  "capacidade_total_de_ligacao_do_ferro",
                  "saturacao_transferrina", "indice_de_saturacao_transferrina"],
    "imunologia": ["anti_tpo", "fan", "fator_reumatoide", "aslo",
                   "pcr_qualitativo", "pcr_quantitativo",
                   "ige_imunoglobulina_e", "hbsag", "anti_hbs", "anti_hcv",
                   "hiv_1_e_2", "htlv", "vdrl", "fta_abs_igg", "fta_abs_igm",
                   "citomegalovirus_igg", "citomegalovirus_igm",
                   "chlamydia_trachomatis_igg", "chlamydia_trachomatis_igm",
                   "anti_gliadina_iga", "anti_gliadina_igg",
                   "anti_gliadina_igm", "endomisio_iga", "endomisio_igg",
                   "endomisio_igm", "transglutaminase_iga",
                   "transglutaminase_igg", "dengue_igg_igm_teste_rapido",
                   "cd4", "cd8"],
    "urinalise": ["parcial_de_urina"],
    "fezes": ["parasitologico_de_fezes", "coprologico_funcional",
              "pesquisa_de_leucocitos_nas_fezes", "pesquisa_de_sangue_oculto",
              "pesquisa_de_rotavirus"],
    "microbiologia": ["urocultura", "bacterioscopia_de_urina",
                      "dst_s_pcr_4_patogenos", "dst_s_pcr_7_patogenos",
                      "covid_19_deteccao_por_pcr", "covid_19_ag_teste_rapido",
                      "covid_19_influenza_a_e_b_teste_rapido",
                      "influenza_a_e_b", "rsv_virus_sincicial_respiratorio",
                      "painel_respiratorio_covid_19_influenza_a_e_b_e_rsv"],
    "marcadores": ["psa_livre", "psa_total", "psa_total_e_livre",
                   "alfa_fetoproteina", "tireoglobulina"],
}

# Sinônimos de USO CORRENTE — o que a equipe digita e hoje não acha.
SINONIMOS = {
    "hemoglobina_glicada_db": "HbA1c, A1C, Hemoglobina A1c, Glicohemoglobina",
    "hemoglobina_glicada_urgente": "HbA1c, A1C, Hemoglobina A1c, Glicohemoglobina",
    "glicose": "Glicemia, Glicemia de jejum",
    "curva_de_tolerancia_a_glicose": "TOTG, Curva glicêmica",
    "parcial_de_urina": "EAS, Urina tipo 1, Urina rotina, Sumário de urina",
    "urocultura": "Cultura de urina",
    "parasitologico_de_fezes": "EPF, Protoparasitológico, Exame de fezes",
    "pesquisa_de_sangue_oculto": "PSOF, Sangue oculto nas fezes",
    "hemograma_completo": "Hemograma, Hemo",
    "vhs": "VSG, Velocidade de hemossedimentação",
    "tipagem_sanguinea": "Grupo sanguíneo, ABO, Fator Rh",
    "tap": "TP, Tempo de protrombina, INR, RNI",
    "kptt": "TTPA, TTPa, Tempo de tromboplastina parcial ativada",
    "d_dimero": "Dímero D",
    "tgo": "AST, Aspartato aminotransferase",
    "tgp": "ALT, Alanina aminotransferase",
    "gama_gt": "GGT, Gama glutamil transferase",
    "creatinina_serica": "Creatinina",
    "ureia": "Uréia",
    "acido_urico": "Urato",
    "colesterol_total": "CT",
    "colesterol_hdl": "HDL",
    "colesterol_ldl": "LDL",
    "colesterol_vldl": "VLDL",
    "lipidograma": "Perfil lipídico, Triglicerídeos, Triglicérides",
    "cpk": "CK, Creatinoquinase",
    "ckmb": "CK-MB",
    "bnp": "Peptídeo natriurético",
    "microalbuminuria_isolada": "Albuminúria",
    "pcr_quantitativo": "Proteína C reativa quantitativa",
    "pcr_qualitativo": "Proteína C reativa qualitativa",
    "tsh_db": "Hormônio tireoestimulante, Tireotrofina",
    "tsh_urgente": "Hormônio tireoestimulante, Tireotrofina",
    "t4_livre": "T4L, Tiroxina livre",
    "t3_livre": "T3L",
    "t4_total": "Tiroxina",
    "t3_total": "Triiodotironina",
    "insulina": "Insulinemia",
    "igf_1_somatomedina": "Somatomedina C",
    "prolactina": "PRL",
    "hormonio_antimulleriano": "AMH, Antimülleriano",
    "beta_hcg_qualitativo": "Teste de gravidez, BHCG, hCG",
    "beta_hcg_quantitativo_db": "Teste de gravidez, BHCG, hCG",
    "beta_hcg_quantitativo_urgente": "Teste de gravidez, BHCG, hCG",
    "psa_total": "Antígeno prostático específico",
    "vitamina_d": "25-OH vitamina D, 25-hidroxivitamina D",
    "vitamina_b12": "Cobalamina",
    "acido_folico": "Folato",
    "fan": "Fator antinúcleo, Anticorpo antinúcleo",
    "hbsag": "Antígeno de superfície da hepatite B, Hepatite B",
    "anti_hbs": "Imunidade hepatite B",
    "anti_hcv": "Hepatite C",
    "hiv_1_e_2": "Anti-HIV",
    "vdrl": "Sífilis",
    "ige_imunoglobulina_e": "Imunoglobulina E",
    "papanicolau": "Preventivo, Citopatológico, Citologia oncótica",
}


# 27/09/2026 — exames acrescentados para os painéis novos.
SUBCATEGORIA.setdefault('bioquimica', []).extend(['triglicerideos', 'gasometria_arterial'])
SUBCATEGORIA.setdefault('fezes', []).extend(['h_pylori_antigeno_fecal', 'calprotectina_fecal'])
SUBCATEGORIA.setdefault('hormonios', []).extend(['acth'])
SUBCATEGORIA.setdefault('imagem', []).extend(['rx_torax', 'rx_coluna_lombar', 'rx_coluna_cervical', 'rx_joelho', 'rx_ombro', 'rx_quadril', 'rx_punho_mao', 'rx_tornozelo_pe', 'rx_seios_face', 'us_abdome_total', 'us_tireoide', 'us_pelvico_transvaginal', 'us_mamas', 'mamografia', 'us_prostata', 'us_rins_vias', 'us_obstetrico', 'us_articular', 'doppler_carotidas', 'tc_torax', 'tc_cranio', 'tc_abdome', 'rm_cranio', 'rm_coluna_lombar', 'rm_joelho', 'rm_ombro', 'densitometria_ossea'])
SUBCATEGORIA.setdefault('imunologia', []).extend(['anti_ccp', 'hla_b27', 'complemento_c3_c4', 'toxoplasmose_igg', 'toxoplasmose_igm'])
SUBCATEGORIA.setdefault('marcadores', []).extend(['cea', 'ca_125', 'ca_19_9', 'ca_15_3'])
SUBCATEGORIA.setdefault('microbiologia', []).extend(['cultura_escarro', 'baar_escarro'])
SUBCATEGORIA.setdefault('outros', []).extend(['eletrocardiograma', 'ecocardiograma', 'teste_ergometrico', 'holter_24h', 'espirometria', 'polissonografia', 'eletroencefalograma', 'eletroneuromiografia', 'endoscopia_digestiva_alta', 'colonoscopia'])
SUBCATEGORIA.setdefault('vitaminas', []).extend(['magnesio'])
SINONIMOS.update({'triglicerideos': 'TG, Triglicérides', 'magnesio': 'Mg', 'cea': 'Antígeno carcinoembrionário', 'ca_125': 'CA-125', 'ca_19_9': 'CA19.9', 'ca_15_3': 'CA15.3', 'h_pylori_antigeno_fecal': 'Helicobacter pylori, H pylori', 'calprotectina_fecal': 'Calprotectina', 'anti_ccp': 'Anti-peptídeo citrulinado', 'hla_b27': 'HLA B27', 'complemento_c3_c4': 'C3, C4', 'cultura_escarro': 'Escarro cultura', 'baar_escarro': 'BAAR, Baciloscopia, Tuberculose', 'gasometria_arterial': 'Gasometria', 'acth': 'Corticotrofina', 'toxoplasmose_igg': 'Toxo IgG', 'toxoplasmose_igm': 'Toxo IgM', 'teste_do_pezinho': 'Triagem neonatal, Pezinho', 'rx_torax': 'RX tórax, Radiografia de tórax, Raio X pulmão', 'rx_coluna_lombar': 'RX coluna lombar', 'rx_coluna_cervical': 'RX coluna cervical', 'rx_joelho': 'RX joelho', 'rx_ombro': 'RX ombro', 'rx_quadril': 'RX bacia, RX quadril', 'rx_punho_mao': 'RX mão, Idade óssea', 'rx_tornozelo_pe': 'RX pé, RX tornozelo', 'rx_seios_face': 'RX seios da face, Sinusite', 'us_abdome_total': 'USG abdome, Ecografia abdominal', 'us_tireoide': 'USG tireoide', 'us_pelvico_transvaginal': 'USG transvaginal, US pélvico', 'us_mamas': 'USG mamas', 'mamografia': 'Mamografia', 'us_prostata': 'USG próstata', 'us_rins_vias': 'USG rins, USG vias urinárias', 'us_obstetrico': 'USG obstétrico', 'us_articular': 'USG articular, US de partes moles', 'doppler_carotidas': 'Doppler carótidas', 'tc_torax': 'TC tórax', 'tc_cranio': 'TC crânio', 'tc_abdome': 'TC abdome', 'rm_cranio': 'RM crânio, Ressonância magnética de encéfalo', 'rm_coluna_lombar': 'RM coluna lombar', 'rm_joelho': 'RM joelho', 'rm_ombro': 'RM ombro', 'densitometria_ossea': 'DMO, Densitometria', 'eletrocardiograma': 'ECG, Eletro', 'ecocardiograma': 'Eco, Ecocardiograma transtorácico', 'teste_ergometrico': 'Teste de esforço, Esteira', 'holter_24h': 'Holter', 'espirometria': 'Prova de função pulmonar', 'polissonografia': 'Exame do sono', 'eletroencefalograma': 'EEG', 'eletroneuromiografia': 'ENMG', 'endoscopia_digestiva_alta': 'EDA, Endoscopia', 'colonoscopia': 'Colono'})


# 27/09/2026 — subcategorias novas e exames para as que tinham poucos.
# Os de urina saem de Bioquímica; os funcionais, de Outros.
_MOVIDOS = ['colonoscopia', 'creatinina_de_24h', 'creatinina_urinaria', 'ecocardiograma', 'eletrocardiograma', 'eletroencefalograma', 'eletroneuromiografia', 'endoscopia_digestiva_alta', 'holter_24h', 'microalbuminuria_de_24h', 'microalbuminuria_isolada', 'polissonografia', 'proteina_urinaria', 'proteina_urinaria_de_24h', 'teste_ergometrico']
for _chave in SUBCATEGORIA:
    SUBCATEGORIA[_chave] = [x for x in SUBCATEGORIA[_chave] if x not in _MOVIDOS]
SUBCATEGORIA.setdefault('cardiologicos', []).extend(['mapa_24h', 'eletrocardiograma', 'ecocardiograma', 'teste_ergometrico', 'holter_24h'])
SUBCATEGORIA.setdefault('endoscopia', []).extend(['retossigmoidoscopia', 'nasofibrolaringoscopia', 'colposcopia', 'cistoscopia', 'endoscopia_digestiva_alta', 'colonoscopia'])
SUBCATEGORIA.setdefault('fezes', []).extend(['coprocultura', 'elastase_fecal'])
SUBCATEGORIA.setdefault('hematologia', []).extend(['coombs_direto', 'coombs_indireto', 'esfregaco_sangue'])
SUBCATEGORIA.setdefault('imagem', []).extend(['us_doppler_venoso_mmii', 'us_doppler_arterial_mmii', 'us_bolsa_escrotal', 'us_partes_moles', 'us_cervical', 'rx_abdome', 'tc_seios_face', 'rm_pelve', 'angiotomografia_coronarias', 'us_morfologico'])
SUBCATEGORIA.setdefault('neurofisiologia', []).extend(['bera', 'eletroencefalograma', 'eletroneuromiografia', 'polissonografia'])
SUBCATEGORIA.setdefault('outros', []).extend(['audiometria', 'imitanciometria', 'teste_caminhada_6min', 'oximetria_noturna', 'prova_funcao_pulmonar'])
SUBCATEGORIA.setdefault('urinalise', []).extend(['calcio_urinario_24h', 'acido_urico_urinario_24h', 'citrato_urinario_24h', 'relacao_albumina_creatinina', 'sodio_urinario', 'hemacias_dismorficas', 'proteina_urinaria', 'proteina_urinaria_de_24h', 'microalbuminuria_isolada', 'microalbuminuria_de_24h', 'creatinina_urinaria', 'creatinina_de_24h'])
SINONIMOS.update({'calcio_urinario_24h': 'Calciúria', 'acido_urico_urinario_24h': 'Uricosúria', 'citrato_urinario_24h': 'Citratúria', 'relacao_albumina_creatinina': 'RAC, Albuminúria amostra isolada', 'sodio_urinario': 'Natriúria', 'hemacias_dismorficas': 'Dismorfismo eritrocitário', 'coombs_direto': 'Antiglobulina direta', 'coombs_indireto': 'Pesquisa de anticorpos irregulares', 'esfregaco_sangue': 'Hematoscopia, Lâmina', 'coprocultura': 'Cultura de fezes', 'elastase_fecal': 'Elastase', 'us_doppler_venoso_mmii': 'Doppler venoso, Trombose', 'us_doppler_arterial_mmii': 'Doppler arterial', 'us_bolsa_escrotal': 'USG testículos', 'us_partes_moles': 'USG partes moles, Nódulo, Cisto', 'us_cervical': 'USG pescoço, Linfonodos', 'rx_abdome': 'RX abdome', 'tc_seios_face': 'TC seios da face, Sinusite', 'rm_pelve': 'RM pelve', 'angiotomografia_coronarias': 'Angio TC coronárias, Escore de cálcio', 'us_morfologico': 'Morfológico', 'mapa_24h': 'MAPA, Pressão 24 horas', 'retossigmoidoscopia': 'Retossigmoidoscopia flexível', 'nasofibrolaringoscopia': 'Nasofibroscopia, Laringoscopia', 'colposcopia': 'Colposcopia', 'cistoscopia': 'Uretrocistoscopia', 'bera': 'BERA, PEATE', 'audiometria': 'Audiometria', 'imitanciometria': 'Impedanciometria', 'teste_caminhada_6min': 'TC6', 'oximetria_noturna': 'Oximetria', 'prova_funcao_pulmonar': 'PFP, Volumes pulmonares, Difusão'})
#: Para a migração: nova casa ← subcategoria de fábrica, por exame.
MOVER_DE_FABRICA = {'urinalise': ('bioquimica', ['proteina_urinaria', 'proteina_urinaria_de_24h', 'microalbuminuria_isolada', 'microalbuminuria_de_24h', 'creatinina_urinaria', 'creatinina_de_24h']), 'cardiologicos': ('outros', ['eletrocardiograma', 'ecocardiograma', 'teste_ergometrico', 'holter_24h']), 'endoscopia': ('outros', ['endoscopia_digestiva_alta', 'colonoscopia']), 'neurofisiologia': ('outros', ['eletroencefalograma', 'eletroneuromiografia', 'polissonografia'])}


class GzClinicaExameCatalogoOrganizacao(models.Model):
    _inherit = "gz.clinica.exame.catalogo"

    # Busca por nome, código OU sinônimo — inclusive na lista suspensa da
    # requisição, onde o médico digita "HbA1c" ou "EAS".
    _rec_names_search = ["name", "codigo", "sinonimos"]

    subcategoria_id = fields.Many2one(
        "gz.clinica.exame.subcategoria", string="Subcategoria", index=True,
        ondelete="restrict",
        domain="[('categoria', '=', categoria)]",
        help="Setor do laboratório. Em branco = ainda não classificado.")
    sinonimos = fields.Char(
        "Sinônimos",
        help="Outros nomes pelos quais o exame é procurado, separados por "
             "vírgula (ex.: HbA1c, A1C). A busca considera estes nomes.")
    # A MESMA tabela que o painel já usa (exame_ids): o exame aparece uma
    # vez só no catálogo, e o painel apenas o referencia. Restrito aos
    # grupos que acessam painéis — recepção e portal também leem o catálogo.
    painel_ids = fields.Many2many(
        "gz.clinica.exame.painel",
        "gz_clinica_exame_catalogo_gz_clinica_exame_painel_rel",
        "gz_clinica_exame_catalogo_id", "gz_clinica_exame_painel_id",
        string="Painéis",
        groups="gz_clinica.group_medico,gz_clinica.group_dentista,gz_clinica.group_gestor",
        help="Painéis em que este exame está. Útil antes de desativá-lo.")

    @api.depends("name", "sinonimos")
    @api.depends_context("gz_mostrar_sinonimos")
    def _compute_display_name(self):
        """Sinônimos como DICA, só onde o médico escolhe o exame.

        O nome de exibição vale para todo o sistema (listas, relatórios, a
        solicitação impressa); por isso a dica só aparece com o contexto
        `gz_mostrar_sinonimos`, e só os dois primeiros."""
        super()._compute_display_name()
        if not self.env.context.get("gz_mostrar_sinonimos"):
            return
        for rec in self:
            termos = [t.strip() for t in (rec.sinonimos or "").split(",")
                      if t.strip()][:2]
            if termos:
                rec.display_name = "%s · %s" % (rec.name, ", ".join(termos))

    @api.onchange("categoria")
    def _onchange_categoria_subcategoria(self):
        if self.subcategoria_id and self.subcategoria_id.categoria != self.categoria:
            self.subcategoria_id = False

    @api.model
    def _gz_classificar_catalogo(self):
        """Subcategoria e sinônimos dos exames de fábrica, SÓ ONDE VAZIO.

        Chamado na instalação e na migração; rodar de novo nunca desfaz o
        que a clínica ajustou à mão."""
        feitos = 0
        for chave, exames in SUBCATEGORIA.items():
            sub = self.env.ref("gz_clinica.exame_subcategoria_%s" % chave,
                               raise_if_not_found=False)
            if not sub:
                continue
            for xid in exames:
                exame = self.env.ref("gz_clinica.exame_%s" % xid,
                                     raise_if_not_found=False)
                if exame and not exame.subcategoria_id:
                    exame.subcategoria_id = sub
                    feitos += 1
        for xid, texto in SINONIMOS.items():
            exame = self.env.ref("gz_clinica.exame_%s" % xid,
                                 raise_if_not_found=False)
            if exame and not exame.sinonimos:
                exame.sinonimos = texto
                feitos += 1
        return feitos
