# -*- coding: utf-8 -*-
"""19.0.85.7.0 — onda 2 · O2E (J2): o aviso ao associado não promete cancelar "aqui no portal".

O texto-padrão do aviso legal (`contexto/dominio.md`, "O aviso legal") diz "Você pode cancelar
quando quiser, aqui no portal ou diretamente com a sua distribuidora". O portal NÃO cancela o
convênio (o cancelamento do titular é presencial, FR14, até o advogado responder o J2) — e, desde
a O2E, nem tira dependente: só pede. O texto não pode prometer o que o sistema não faz.

O que esta migração faz, por convênio (`res.partner` com `is_convenio`), nos campos "Aviso ao
associado" (`aviso_legal`) e "Como cancelar" (`como_cancelar`), em todos os idiomas:
* troca SÓ a frase exata `FRASE_ANTIGA` por `FRASE_NOVA` (o resto do texto fica como está);
* deixa uma nota no histórico do convênio (o que mudou, e que a redação vai ao advogado — J2);
* o texto que fala em cancelar "no portal" com outra redação NÃO é mexido: vai para o log, para
  alguém revisar à mão.
Idempotente (rodar de novo não acha mais a frase) e não apaga nada: os termos de adesão já
assinados guardam o PDF deles.
"""
import logging
import re

from markupsafe import Markup

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

FRASE_ANTIGA = "aqui no portal ou diretamente com a sua distribuidora"
FRASE_NOVA = "na recepção da sua unidade ou diretamente com a sua distribuidora"
CAMPOS = ("aviso_legal", "como_cancelar")
#: outra redação que promete cancelar pelo portal (só avisa; não muda)
OUTRA_PROMESSA = re.compile(r"cancel\w*[^.]{0,80}\bportal\b|\bportal\b[^.]{0,80}cancel\w*",
                            re.IGNORECASE)


def ajustar(env):
    """(ajustados, a_revisar): os convênios com a frase trocada e os que ainda falam em cancelar
    pelo portal com outra redação."""
    cr = env.cr
    env.flush_all()
    ajustados, a_revisar = set(), set()
    for campo in CAMPOS:
        cr.execute("""
            UPDATE res_partner
               SET {campo} = (SELECT jsonb_object_agg(key, replace(value, %(antiga)s, %(nova)s))
                                FROM jsonb_each_text({campo}))
             WHERE is_convenio IS TRUE AND {campo} IS NOT NULL
               AND {campo}::text LIKE %(como)s
         RETURNING id
        """.format(campo=campo), {"antiga": FRASE_ANTIGA, "nova": FRASE_NOVA,
                                  "como": "%%%s%%" % FRASE_ANTIGA})
        ajustados.update(linha[0] for linha in cr.fetchall())
        cr.execute("SELECT id, {campo}::text FROM res_partner WHERE is_convenio IS TRUE "
                   "AND {campo} IS NOT NULL".format(campo=campo))
        for parceiro_id, texto in cr.fetchall():
            if OUTRA_PROMESSA.search(re.sub(r"<[^>]+>", " ", texto or "")):
                a_revisar.add(parceiro_id)
    Parceiro = env["res.partner"].with_context(active_test=False)
    if ajustados:
        Parceiro.invalidate_model(list(CAMPOS))
        for convenio in Parceiro.browse(sorted(ajustados)):
            convenio.message_post(body=Markup(
                "<p>Aviso ao associado ajustado (onda 2, J2): onde dizia "
                "&quot;%s&quot; agora diz &quot;%s&quot;. O portal não cancela o convênio. "
                "A redação vai ao advogado (J2).</p>") % (FRASE_ANTIGA, FRASE_NOVA),
                subtype_xmlid="mail.mt_note")
    return sorted(ajustados), sorted(a_revisar)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    ajustados, a_revisar = ajustar(env)
    _logger.info("gz_clinica 19.0.85.7.0 (O2E, J2): aviso ao associado ajustado em %s convênio(s) "
                 "%s.", len(ajustados), ajustados)
    if a_revisar:
        _logger.warning("gz_clinica 19.0.85.7.0 (O2E, J2): convênio(s) %s ainda falam em cancelar "
                        "pelo portal (outra redação): revise o \"Aviso ao associado\" à mão.",
                        a_revisar)
