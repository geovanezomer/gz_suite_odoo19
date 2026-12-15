# -*- coding: utf-8 -*-
"""Classifica os painéis de exames EXISTENTES nas categorias (26/09/2026).

O arquivo de painéis é `noupdate`: na produção, a atualização não
reaplica campos aos 26 painéis que já existem. Esta migração faz isso,
casando pelo IDENTIFICADOR do painel (não pelo nome, que a clínica pode
ter editado) e só onde a categoria está VAZIA — rodar de novo nunca
desfaz uma classificação feita à mão. Painel apagado ou sem
identificador fica como está, para classificação manual.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

MAPA = {
    "painel_anemia": "investigacao",
    "painel_checkup_adulto": "rotina",
    "painel_checkup_homem": "homem",
    "painel_checkup_idoso": "rotina",
    "painel_checkup_mulher": "mulher",
    "painel_coagulacao": "investigacao",
    "painel_diabetes": "cardiometabolico",
    "painel_doenca_celiaca": "investigacao",
    "painel_dor_toracica": "cardio_urgencia",
    "painel_funcao_hepatica": "investigacao",
    "painel_funcao_renal": "renal",
    "painel_gastro": "investigacao",
    "painel_hormonal_feminino": "mulher",
    "painel_hormonal_masculino": "homem",
    "painel_infeccao_urinaria": "infecto",
    "painel_ist": "infecto",
    "painel_perfil_lipidico": "cardiometabolico",
    "painel_pre_natal": "mulher",
    "painel_pre_operatorio": "procedimentos",
    "painel_prostata": "homem",
    "painel_resistencia_insulina": "cardiometabolico",
    "painel_reumatologico": "musculo",
    "painel_risco_cardiovascular": "cardiometabolico",
    "painel_sindrome_gripal": "infecto",
    "painel_tireoide": "hormonal",
    "painel_vitaminas": "rotina",
}


# Especialidade dos painéis EXISTENTES, onde a associação é evidente. Os
# gerais (check-up do adulto, pré-operatório) ficam sem: servem a todos.
ESPECIALIDADE = {
    "painel_anemia": "hematologia",
    "painel_checkup_homem": "urologia",
    "painel_checkup_idoso": "geriatria",
    "painel_checkup_mulher": "ginecologia",
    "painel_coagulacao": "hematologia",
    "painel_diabetes": "endocrinologia",
    "painel_doenca_celiaca": "gastroenterologia",
    "painel_dor_toracica": "cardiologia",
    "painel_funcao_hepatica": "gastroenterologia",
    "painel_funcao_renal": "nefrologia",
    "painel_gastro": "gastroenterologia",
    "painel_hormonal_feminino": "ginecologia",
    "painel_hormonal_masculino": "urologia",
    "painel_infeccao_urinaria": "infectologia",
    "painel_ist": "infectologia",
    "painel_perfil_lipidico": "cardiologia",
    "painel_pre_natal": "ginecologia",
    "painel_prostata": "urologia",
    "painel_resistencia_insulina": "endocrinologia",
    "painel_reumatologico": "reumatologia",
    "painel_risco_cardiovascular": "cardiologia",
    "painel_sindrome_gripal": "infectologia",
    "painel_tireoide": "endocrinologia",
    "painel_vitaminas": "nutrologia",
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    feitos = 0
    for painel_xid, categoria in MAPA.items():
        painel = env.ref("gz_clinica.%s" % painel_xid, raise_if_not_found=False)
        cat = env.ref("gz_clinica.painel_categoria_%s" % categoria,
                      raise_if_not_found=False)
        if not painel or not cat or painel.categoria_id:
            continue
        painel.with_context(active_test=False).categoria_id = cat
        feitos += 1
    for painel_xid, esp in ESPECIALIDADE.items():
        painel = env.ref("gz_clinica.%s" % painel_xid, raise_if_not_found=False)
        especialidade = env.ref("gz_clinica.esp_%s" % esp, raise_if_not_found=False)
        if not painel or not especialidade or painel.especialidade_id:
            continue
        painel.especialidade_id = especialidade
        feitos += 1
    _logger.info("GZ Clínica: %s classificação(ões) de painéis aplicadas.", feitos)
    # Catálogo (26/09/2026): subcategoria e sinônimos dos exames de
    # fábrica, só onde vazio — o mesmo método da instalação.
    n = env["gz.clinica.exame.catalogo"].with_context(
        active_test=False)._gz_classificar_catalogo()
    _logger.info("GZ Clínica: catálogo — %s campo(s) preenchido(s).", n)
