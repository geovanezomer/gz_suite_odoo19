# -*- coding: utf-8 -*-
"""Motivo e quem cancelou, tirados do histórico das consultas canceladas.

Até a v83 o motivo do cancelamento existia só como TEXTO no histórico
(`cancelar_consulta_wizard.py:53-55`, "Motivo: <rótulo>" / "Obs: …"), e o
cancelamento pela clínica por ausência do profissional deixava "Cancelada
pela clínica — <detalhe>. Não conta como falta…". A v84 grava o motivo em
campo (`gz_cancelamento_*`), que é o que o relatório agrupa.

Para cada consulta cancelada SEM motivo (a migração é idempotente):

* procura a última nota de cancelamento — na consulta ou, quando não há
  (o portal só anotava na ficha do paciente), na ficha do paciente com o
  número da consulta;
* "Motivo: <rótulo>" → código (rótulos da v83 e da v84); rótulo
  desconhecido → "outro", com o rótulo como detalhe;
* "Cancelada pela clínica" → `profissional_ausente`;
* sem nota, ou nota sem motivo → "outro";
* `quem` vem de QUEM_POR_MOTIVO; no "outro" é a clínica (o canal da época
  não foi registrado — por isso o canal fica vazio);
* data e antecedência vêm da data da nota, quando há nota.

SQL direto (leitura do histórico e gravação dos campos novos): sem ORM,
sem recomputes e sem disparar a régua de mensagens.
"""
import html
import logging
import re

from odoo.addons.gz_clinica.models.gz_selecoes import (
    MOTIVOS_CANCELAMENTO, QUEM_POR_MOTIVO,
)

_logger = logging.getLogger(__name__)

#: Rótulo no histórico (minúsculas) → código. Os da v83 (assistente antigo)
#: e os da v84 (MOTIVOS_CANCELAMENTO).
ROTULOS = dict(
    {rotulo.lower(): codigo for codigo, rotulo in MOTIVOS_CANCELAMENTO},
    **{
        "paciente desmarcou": "paciente_desmarcou",
        "clínica desmarcou": "clinica_desmarcou",
        "erro de agendamento": "erro_agendamento",
        "outro": "outro",
    })

_PELA_CLINICA = re.compile(
    r"Cancelada pela clínica\s*[—-]\s*(.+?)\.\s*Não conta como falta", re.S)


def _texto(corpo):
    """HTML da nota → texto, uma linha por <br>/<p>."""
    corpo = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", corpo or "")
    return html.unescape(re.sub(r"<[^>]+>", "", corpo))


def ler_cancelamento(corpo):
    """(motivo, detalhe) de uma nota de cancelamento; None se não for uma."""
    texto = _texto(corpo)
    if "Cancelada pela clínica" in texto:
        achado = _PELA_CLINICA.search(texto)
        return "profissional_ausente", (
            achado.group(1).strip() if achado else None)
    if "Consulta cancelada" not in texto:
        return None
    motivo = detalhe = None
    for linha in texto.splitlines():
        linha = linha.strip()
        if linha.startswith("Motivo:"):
            rotulo = linha[len("Motivo:"):].strip()
            motivo = ROTULOS.get(rotulo.lower())
            if not motivo:
                motivo, detalhe = "outro", rotulo or None
        elif linha.startswith("Obs:"):
            obs = linha[len("Obs:"):].strip()
            detalhe = "%s — %s" % (detalhe, obs) if detalhe and obs \
                else (obs or detalhe)
    return motivo or "outro", detalhe or None


def _cita(corpo, numero):
    """A nota da ficha do paciente fala DESTA consulta?"""
    return bool(numero) and re.search(
        re.escape(numero) + r"(?![\w/])", corpo or "") is not None


def migrate(cr, version):
    cr.execute("""
        SELECT id, name, paciente_id, data_hora
          FROM gz_clinica_consulta
         WHERE estado = 'cancelada' AND gz_cancelamento_motivo IS NULL
    """)
    consultas = cr.fetchall()
    if not consultas:
        _logger.info("post-40: nenhuma consulta cancelada sem motivo.")
        return

    ids = [c[0] for c in consultas]
    cr.execute("""
        SELECT res_id, id, date, body::text
          FROM mail_message
         WHERE model = 'gz.clinica.consulta' AND res_id = ANY(%s)
           AND (body::text LIKE '%%Consulta cancelada%%'
                OR body::text LIKE '%%Cancelada pela clínica%%')
    """, (ids,))
    notas = {}                       # consulta → [(data, id, corpo)]
    for res_id, msg_id, data, corpo in cr.fetchall():
        notas.setdefault(res_id, []).append((data, msg_id, corpo))

    pacientes = list({c[2] for c in consultas if c[2]})
    da_ficha = {}                    # paciente → [(data, id, corpo)]
    if pacientes:
        cr.execute("""
            SELECT res_id, id, date, body::text
              FROM mail_message
             WHERE model = 'res.partner' AND res_id = ANY(%s)
               AND body::text LIKE '%%Consulta cancelada%%'
        """, (pacientes,))
        for res_id, msg_id, data, corpo in cr.fetchall():
            da_ficha.setdefault(res_id, []).append((data, msg_id, corpo))

    contagem = {}
    for consulta_id, numero, paciente_id, data_hora in consultas:
        candidatas = list(notas.get(consulta_id, []))
        candidatas += [n for n in da_ficha.get(paciente_id, [])
                       if _cita(n[2], numero)]
        motivo, detalhe, cancelado_em = "outro", None, None
        if candidatas:
            # A última nota manda: cancelada, reaberta e cancelada de novo
            # fica com o último motivo.
            data, _msg, corpo = max(candidatas, key=lambda n: (n[0], n[1]))
            lido = ler_cancelamento(corpo)
            if lido:
                motivo, detalhe = lido
                cancelado_em = data
        antecedencia = None
        if cancelado_em and data_hora:
            antecedencia = round(
                (data_hora - cancelado_em).total_seconds() / 3600.0, 2)
        cr.execute("""
            UPDATE gz_clinica_consulta
               SET gz_cancelamento_motivo = %s,
                   gz_cancelamento_quem = %s,
                   gz_cancelamento_obs = %s,
                   gz_cancelado_em = %s,
                   gz_cancelamento_antecedencia_h = %s
             WHERE id = %s
        """, (motivo, QUEM_POR_MOTIVO.get(motivo, "clinica"), detalhe,
              cancelado_em, antecedencia, consulta_id))
        contagem[motivo] = contagem.get(motivo, 0) + 1

    _logger.info("post-40: motivo gravado em %s consulta(s) cancelada(s): %s",
                 len(consultas), ", ".join(
                     "%s %s" % (m, n) for m, n in sorted(contagem.items())))
