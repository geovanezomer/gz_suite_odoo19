# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    papel = env.ref("gz_clinica.papel_funcionario", raise_if_not_found=False)
    if papel:
        # O nome é traduzível: sem gravar em pt_BR, a tela continuaria
        # mostrando "Funcionários".
        papel.write({"codigo": "clt", "name": "Colaboradores CLT"})
        papel.with_context(lang="pt_BR").write({"name": "Colaboradores CLT"})
    Partner = env["res.partner"].with_context(active_test=False)
    dominio = ["|", "|", "|", ("is_paciente", "=", True),
               ("employee_ids", "!=", False), ("supplier_rank", ">", 0),
               ("gz_papel_ids", "!=", False)]
    if "agent" in Partner._fields:
        dominio = ["|", ("agent", "=", True)] + dominio
    ids = Partner.search(dominio).ids
    for inicio in range(0, len(ids), 500):
        Partner.browse(ids[inicio:inicio + 500])._compute_gz_papeis()
        env.flush_all()
