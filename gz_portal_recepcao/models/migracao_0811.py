# -*- coding: utf-8 -*-
"""Obra 0811 (item 8, Q6; BUG-03 passo 4) — a rotina da migração 19.0.6.14.0: o e-mail digitado no
"Editar contrato" que ficou nos termos AINDA NÃO ASSINADOS.

Até a 19.0.6.13.0, o e-mail digitado no Editar ia para o termo aditivo (`gz_aditivo_dados`), para
a parte contratante e para o signatário de TODO termo do envio (aditivo, troca de UC, exclusão): a
cópia assinada e o código da página do `gz_sign` iam a um e-mail não provado e, na assinatura, o
aditivo gravava esse e-mail no cadastro. Agora o Editar usa sempre o e-mail do cadastro (trocar
e-mail é o "Atualizar contato") e o núcleo tira o e-mail da lista do aditivo — o aditivo que ainda
levasse a chave falharia na assinatura.

Uso único, só pelo `migrations/19.0.6.14.0/post-migrate.py` (e pelo teste). SQL nas gravações:
sem tracking, sem as travas de texto do contrato e sem invalidar o PDF já enviado. Não é modelo.
"""
import json
import logging

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR

from .editar import aditivo_sem_email, dados_sem_email

_logger = logging.getLogger(__name__)

#: os estados do termo ainda não assinado
TERMOS_NAO_ASSINADOS = ("rascunho", "gerado", "em_assinatura")


def aditivos_com_email(env, estados=TERMOS_NAO_ASSINADOS):
    """Quantos termos aditivos nos `estados` ainda trazem o e-mail do titular (contagem)."""
    env.cr.execute("""
        SELECT count(*) FROM gz_contrato
         WHERE estado IN %s AND jsonb_typeof(gz_aditivo_dados -> 'titular') = 'object'
           AND (gz_aditivo_dados -> 'titular') ? 'email'""", (tuple(estados),))
    return env.cr.fetchone()[0]


def email_fora_dos_aditivos(env):
    """Nos aditivos NÃO ASSINADOS com o e-mail digitado: tira a chave `email` dos dados (e o rótulo
    "e-mail") e a linha do e-mail do resumo; nos termos não assinados dos mesmos pedidos, a parte
    contratante e o signatário do titular voltam ao e-mail do CADASTRO (ou a nenhum, se o cadastro
    não tem); cada aditivo ganha a nota e a atividade "chame para o Atualizar contato". O que só
    trocava o e-mail fica sem nada a aplicar (a nota diz que pode ser cancelado). Os já ASSINADOS
    só são contados (o efeito já gravou o e-mail no cadastro: revisar um a um).
    Devolve {"antes", "depois", "partes", "signatarios", "so_email", "assinados_com_email"}."""
    cr = env.cr
    estados = tuple(TERMOS_NAO_ASSINADOS)
    saida = {"antes": aditivos_com_email(env), "partes": 0, "signatarios": 0, "so_email": 0,
             "assinados_com_email": aditivos_com_email(env, ("assinado",))}
    cr.execute("""
        SELECT id, vinculo_id, gz_aditivo_dados, gz_aditivo_resumo FROM gz_contrato
         WHERE estado IN %s AND jsonb_typeof(gz_aditivo_dados -> 'titular') = 'object'
           AND (gz_aditivo_dados -> 'titular') ? 'email' ORDER BY id""", (estados,))
    Contrato = env["gz.contrato"].sudo()
    for contrato_id, vinculo_id, dados, resumo in cr.fetchall():
        novos, resumo_novo = aditivo_sem_email(dados, resumo)
        so_email = not novos
        if so_email:
            saida["so_email"] += 1
            novos = dados_sem_email(dados)
        cr.execute("UPDATE gz_contrato SET gz_aditivo_dados = %s::jsonb, "
                   "gz_aditivo_resumo = %s::jsonb WHERE id = %s",
                   (json.dumps(novos), json.dumps(resumo_novo), contrato_id))
        titular = env["gz.clinica.paciente.convenio"].sudo().browse(vinculo_id).exists().paciente_id
        if titular:
            # os termos NÃO ASSINADOS dos pedidos deste aditivo (o Editar manda aditivo, troca de
            # UC e exclusão juntos, e gravava o e-mail digitado na parte de todos)
            cr.execute("""
                WITH pedidos AS (
                    SELECT adesao_id AS id FROM gz_clinica_adesao_termo_rel
                     WHERE contrato_id = %(c)s
                    UNION SELECT id FROM gz_clinica_adesao WHERE contrato_id = %(c)s
                ), termos AS (
                    SELECT %(c)s AS id
                    UNION SELECT r.contrato_id FROM gz_clinica_adesao_termo_rel r
                      JOIN pedidos p ON p.id = r.adesao_id
                    UNION SELECT a.contrato_id FROM gz_clinica_adesao a
                      JOIN pedidos p ON p.id = a.id WHERE a.contrato_id IS NOT NULL
                )
                SELECT c.id FROM gz_contrato c JOIN termos t ON t.id = c.id
                 WHERE c.estado IN %(e)s""", {"c": contrato_id, "e": estados})
            termos = tuple(linha[0] for linha in cr.fetchall())
            email = titular.email or None
            cr.execute("""
                UPDATE gz_contrato_parte SET email = %s
                 WHERE contrato_id IN %s AND papel = 'contratante' AND partner_id = %s
                   AND email IS DISTINCT FROM %s""", (email, termos, titular.id, email))
            saida["partes"] += cr.rowcount
            cr.execute("""
                UPDATE gz_sign_signer SET email = %s
                 WHERE partner_id = %s AND state IN ('pendente', 'visualizado')
                   AND email IS DISTINCT FROM %s
                   AND request_id IN (SELECT request_id FROM gz_contrato
                                       WHERE id IN %s AND request_id IS NOT NULL)""",
                       (email, titular.id, email, termos))
            saida["signatarios"] += cr.rowcount
        contrato = Contrato.browse(contrato_id)
        # `env._` (não o `_` do módulo): aqui não há `self` nem pedido HTTP para achar a língua
        nota = env._("Gestão de Contratos (obra 0811): o e-mail digitado no Editar não muda mais "
                     "o cadastro nem recebe a cópia — a parte e o signatário voltaram ao e-mail do "
                     "cadastro. Se o titular trocou de e-mail, chame-o para o \"Atualizar "
                     "contato\" (código no e-mail novo).")
        if so_email:
            nota += " " + env._("Este aditivo só trocava o e-mail: assinado, ele não muda nada; "
                                "pode ser cancelado.")
        contrato._message_log(body=nota)
        for responsavel in (contrato.company_id or env.company)._gz_adesao_responsaveis():
            contrato.activity_schedule(
                TIPO_GESTOR, user_id=responsavel.id, note=nota,
                summary=env._("Aditivo %s: chame o titular para o Atualizar contato",
                              contrato.name or ""))
    env.invalidate_all()
    saida["depois"] = aditivos_com_email(env)
    _logger.info("obra 0811 (item 8): aditivos não assinados com e-mail: %(antes)s antes, "
                 "%(depois)s depois (%(so_email)s só de e-mail); %(partes)s parte(s) e "
                 "%(signatarios)s signatário(s) de volta ao e-mail do cadastro; "
                 "%(assinados_com_email)s aditivo(s) JÁ ASSINADO(s) com e-mail (revisar)", saida)
    return saida
