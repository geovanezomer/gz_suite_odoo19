# -*- coding: utf-8 -*-
"""Remove os lancamentos de teste da emissao rapida.

PRESERVA, sempre:
  - account.move 4189  (NFe 00000007, nota fiscal autorizada n. 2)
  - account.payment 528 (PCX1/2026/00007, que a quita)
  - o gz.emissao.registro ligado a 4189

Faz, nesta ordem, que e a unica que funciona:
  1. apaga os pagamentos (a conciliacao viva bloqueia tudo o mais)
  2. traz as faturas para rascunho e apaga
  3. apaga os registros da emissao rapida
  4. zera as sequencias de recibo RC/AAAA/NNNN

So planeja. Para aplicar de verdade:
    -e GZ_APLICAR=1
"""
import os

aplicar = os.environ.get("GZ_APLICAR") == "1"

MOVE_PRESERVAR = 4189
PAY_PRESERVAR = 528

Move = env["account.move"].sudo()
Pay = env["account.payment"].sudo()
Reg = env["gz.emissao.registro"].sudo()
Seq = env["ir.sequence"].sudo()

protegida = Move.browse(MOVE_PRESERVAR)
if not protegida.exists():
    raise Exception("Fatura %s nao existe. Abortado por seguranca."
                    % MOVE_PRESERVAR)
print("")
print("PRESERVADA: %s | estado fiscal %s | numero %s" % (
    protegida.name, protegida.l10n_br_fiscal_state,
    protegida.l10n_br_fiscal_number))

# ------------------------------------------------------------------
pagamentos = Pay.search([("partner_id.name", "ilike", "Geovane Zomer"),
                         ("amount", "=", 1.0),
                         ("id", "!=", PAY_PRESERVAR)])
faturas = Move.search([("move_type", "=", "out_invoice"),
                       ("amount_total", "=", 1.0),
                       ("id", "!=", MOVE_PRESERVAR)])
registros = Reg.search([("move_id", "!=", MOVE_PRESERVAR)])
sequencias = Seq.search([("code", "like", "gz.emissao.recibo")])

print("")
print("A REMOVER")
print("  pagamentos ......... %s  %s" % (len(pagamentos), pagamentos.ids))
print("  faturas ............ %s  %s" % (len(faturas), faturas.ids))
print("  registros emissao .. %s  %s" % (len(registros), registros.ids))
print("  sequencias a zerar . %s  %s" % (
    len(sequencias), [s.code for s in sequencias]))

if MOVE_PRESERVAR in faturas.ids or PAY_PRESERVAR in pagamentos.ids:
    raise Exception("Conjunto invadiu o que deveria ser preservado. Abortado.")

if not aplicar:
    print("")
    print("SIMULACAO. Nada foi gravado. Para aplicar: -e GZ_APLICAR=1")
else:
    print("")
    print("APLICANDO")

    print("  1. pagamentos")
    for p in pagamentos:
        nome = p.name or "rascunho id=%s" % p.id
        try:
            if p.state not in ("draft",):
                p.action_draft()
            p.unlink()
            print("     apagado  %s" % nome)
        except Exception as exc:
            print("     FALHOU   %s -> %s" % (nome, str(exc)[:90]))

    print("  2. faturas")
    for m in faturas:
        nome = m.name or "rascunho id=%s" % m.id
        try:
            if m.state == "posted":
                m.button_draft()
            m.unlink()
            print("     apagada  %s" % nome)
        except Exception as exc:
            # Odoo recusa apagar fatura numerada no meio da cadeia.
            # Nesse caso cancela, que deixa rastro mas nao mente.
            try:
                m.button_cancel()
                print("     CANCELADA (nao apagavel) %s -> %s"
                      % (nome, str(exc)[:70]))
            except Exception as exc2:
                print("     FALHOU   %s -> %s" % (nome, str(exc2)[:90]))

    print("  3. registros da emissao rapida")
    try:
        qtd = len(registros)
        registros.unlink()
        print("     apagados %s" % qtd)
    except Exception as exc:
        print("     FALHOU -> %s" % str(exc)[:120])

    print("  4. sequencias de recibo")
    for s in sequencias:
        try:
            s.write({"number_next_actual": 1})
            for faixa in s.date_range_ids:
                faixa.number_next_actual = 1
            print("     zerada   %s" % s.code)
        except Exception as exc:
            print("     FALHOU   %s -> %s" % (s.code, str(exc)[:90]))

    env.cr.commit()
    print("")
    print("  commit feito.")

print("")
print("CONFERENCIA FINAL")
print("  faturas de R$1 restantes ..: %s" % Move.search_count([
    ("move_type", "=", "out_invoice"), ("amount_total", "=", 1.0)]))
print("  pagamentos de R$1 restantes: %s" % Pay.search_count([
    ("amount", "=", 1.0)]))
print("  registros restantes .......: %s" % Reg.search_count([]))
p = Move.browse(MOVE_PRESERVAR)
print("  %s ...: %s / fiscal %s / nota %s" % (
    p.name, p.state, p.l10n_br_fiscal_state, p.l10n_br_fiscal_number))
print("")
