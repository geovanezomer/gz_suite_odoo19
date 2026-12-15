# -*- coding: utf-8 -*-
"""Desfaz a herança de papéis clínicos no Administrador.

**Por que uma migração, e não bastou corrigir o XML.**

A versão antiga do `security.xml` fazia:

```xml
<record id="group_gestor">
    <field name="implied_ids" eval="[(6,0,[recepcao, medico, dentista])]"/>
```

Removi esse campo do XML — mas **remover um campo do XML não apaga o
que já está gravado**. O Odoo aplica o que o arquivo declara; o que ele
deixou de declarar permanece como estava.

Resultado: em toda base que já tinha instalado a versão antiga, o
Administrador continuava sendo médico e dentista. E toda regra que
diga "médico faz X" continuava valendo para ele — que é exatamente o
labirinto que a separação de papéis existia para evitar.

Foi um teste que pegou (`TestPapeis.test_gestor_nao_e_medico`), no
primeiro `-u` depois da mudança. O código estava certo; o banco, não.

**Preserva quem foi marcado à mão.** Só remove a implicação do GRUPO —
o usuário que tiver o papel clínico marcado no próprio cadastro
continua com ele, porque aquilo foi decisão de alguém.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT d.res_id, d.name
          FROM ir_model_data d
         WHERE d.module = 'gz_clinica'
           AND d.model = 'res.groups'
           AND d.name IN ('group_gestor', 'group_recepcao',
                          'group_medico', 'group_dentista')
    """)
    ids = {nome: res_id for res_id, nome in cr.fetchall()}
    gestor = ids.get("group_gestor")
    if not gestor:
        return

    clinicos = [ids[k] for k in ("group_recepcao", "group_medico",
                                 "group_dentista") if k in ids]
    if not clinicos:
        return

    # `res_groups_implied_rel` é a tabela da relação `implied_ids`.
    # Remover a linha desfaz a herança sem tocar em `res_groups_users_rel`,
    # que é onde mora quem foi marcado à mão.
    cr.execute("""
        DELETE FROM res_groups_implied_rel
         WHERE gid = %s AND hid = ANY(%s)
    """, (gestor, clinicos))
    removidas = cr.rowcount

    if removidas:
        _logger.info(
            "GZ clínica: %s implicação(ões) de papel clínico removidas "
            "do Administrador. Quem tinha o papel marcado no próprio "
            "cadastro continua com ele.", removidas)
