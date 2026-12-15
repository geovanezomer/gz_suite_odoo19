# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID
from odoo.tools import SQL


def aprovar_regras_existentes(env, todas=False):
    """Approval of the rules that exist before ``gzc_aprovada_por_id`` (audit N-1, V29).

    A rule counts as approved by its creator when that creator is the superuser (data files,
    chart of accounts, migrations) or is a Reconciliation Manager now. Any other rule — e.g. a
    partner-mapping rule typed by an accountant — stays unapproved: a Manager approves it with
    "Approve rule" before it can lead to Ready. Idempotent (only empty approvals are filled).

    ``todas=True`` (fresh install, V33): every rule that predates the module is approved - they
    were already in use and nobody can be a Reconciliation Manager yet; only rules created
    afterwards by non-Managers need approval.
    """
    if todas:
        env.cr.execute(SQL(
            """UPDATE account_reconcile_model
                  SET gzc_aprovada_por_id = COALESCE(create_uid, %s)
                WHERE gzc_aprovada_por_id IS NULL""", SUPERUSER_ID))
        n = env.cr.rowcount
        env['account.reconcile.model'].invalidate_model(['gzc_aprovada_por_id'])
        return n
    gestor =env.ref('gz_conciliacao.group_gzc_gestor', raise_if_not_found=False)
    gestores = gestor.all_user_ids.ids if gestor else []
    env.cr.execute(SQL(
        """UPDATE account_reconcile_model
              SET gzc_aprovada_por_id = create_uid
            WHERE gzc_aprovada_por_id IS NULL
              AND create_uid IS NOT NULL
              AND (create_uid = %s OR create_uid = ANY(%s))""",
        SUPERUSER_ID, gestores))
    env['account.reconcile.model'].invalidate_model(['gzc_aprovada_por_id'])
    return env.cr.rowcount


def post_init_hook(env):
    """Run once, right after ``gz_conciliacao`` is installed.

    Data migration from the old suite does NOT go here: it belongs to the
    ``gz_conciliacao_financeiro_br`` bridge. Here: the approval of the rules that already
    exist (:func:`aprovar_regras_existentes`).
    """
    aprovar_regras_existentes(env, todas=True)


def revogar_padroes_tecnicos(env):
    """Revoke learned classification patterns that point to a technical account.

    Before 19.0.1.0.13 a bank line matched against a payment could teach "classify as
    Outstanding Payments" (the outstanding account is the counterpart of such lines), and the
    usual categories offered the bank suspense account. Those accounts are plumbing, never a
    category (``services.contas.contas_tecnicas``). Their patterns are revoked (the engine
    ignores revoked patterns) and the suggestions built from them are recomputed by the job.
    Idempotent.
    """
    from .services import contas as svc_contas
    Padrao = env['gzc.padrao'].sudo()
    revogados = Padrao.browse()
    for company in env['res.company'].sudo().search([]):
        tecnicas = svc_contas.contas_tecnicas(company.env, company)
        if not tecnicas:
            continue
        revogados |= Padrao.search([
            ('company_id', '=', company.id), ('tipo', '=', 'classificacao'),
            ('estado', '=', 'ativo'), ('destino_account_id', 'in', tecnicas.ids)])
    if revogados:
        revogados.write({'estado': 'revogado'})
        env['gzc.sugestao'].sudo().search([('padrao_id', 'in', revogados.ids)]).unlink()
        cron = env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()
    return len(revogados)
