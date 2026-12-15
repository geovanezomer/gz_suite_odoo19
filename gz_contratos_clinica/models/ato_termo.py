# -*- coding: utf-8 -*-
"""Que termo cada ato da alteração do contrato pede (obra 2011, onda 3, O3B — PLANO_O3 §2,
"Tabela ato→termo").

O núcleo (`gz_clinica`) classifica o que a recepção pediu em ATOS (`classificar`:
`{"tipo", "quem", "campos", "assina"}`) e pergunta `_gz_termos_dos_atos(atos)`; lá a resposta é
`[]`, porque o `gz_clinica` não conhece termo (não depende de contratos). Esta ponte responde com
a tabela abaixo. O efeito de cada termo é o `efeito` do tipo de termo (`contrato_clinica.EFEITOS`).

Decisões que a tabela carrega:
* (a) do coordenador, 24/11: a FILIAÇÃO do dependente (nome da mãe/pai) assina — está impressa
  no termo (Anexo I). Ela é `correcao` (aditivo) e nunca `dado_livre`;
* `dado_livre` (D2: endereço sem trocar a UC, sexo, grafia do nome) só fica sem termo quando o ato
  vem com `assina` False — o que o núcleo só faz no Tempo 3 (`D2_LIGADO`). Até lá ele vem como
  aditivo, como hoje;
* `cpf_titular`: o plano põe "aditivo, só o gestor", mas o aditivo do 19 não muda o CPF do
  titular (`CAMPOS_TITULAR_ADITIVO`, `gz_clinica/models/aditivo.py`) — um termo pedido aqui não
  teria efeito. Fica RECUSADO com a porta do gestor (o código do 19 manda);
* os atos recusados (`troca_pessoa`, `cpf_titular`, `troca_convenio`, `readesao`) não chegam aqui
  numa prévia certa (vão em `bloqueios`); se chegarem, é erro, com a porta certa no texto;
* ato desconhecido é erro: termo que ninguém sabe qual é não se manda assinar.
"""
from odoo import api, models
from odoo.exceptions import UserError

#: a ordem em que os termos saem (a mesma do 20: aditivo, exclusão, cancelamento, inclusão)
ORDEM_DOS_TERMOS = ("aditivo", "exclusao", "cancelamento", "inclusao", "adesao")

#: como o ato se conclui
ASSINA = "assina"            # sempre com termo
SEM_TERMO = "sem_termo"      # nunca com termo (o contato muda pelo "Atualizar contato")
CONFORME_D2 = "conforme_d2"  # sem termo só quando o núcleo manda `assina` False (Tempo 3)
RECUSA = "recusa"            # não se faz por aqui: tem outra porta

#: tipo do ato → (efeitos dos termos, como se conclui)
TERMO_DO_ATO = {
    "contato": ((), SEM_TERMO),
    "dado_livre": (("aditivo",), CONFORME_D2),
    "correcao": (("aditivo",), ASSINA),
    "troca_uc": (("aditivo",), ASSINA),
    "inclusao": (("inclusao",), ASSINA),
    "exclusao": (("exclusao",), ASSINA),
    "troca_dependente": (("exclusao", "inclusao"), ASSINA),
    "cancelamento": (("cancelamento",), ASSINA),
    "adesao": (("adesao",), ASSINA),
    "troca_pessoa": ((), RECUSA),
    "cpf_titular": ((), RECUSA),
    "troca_convenio": ((), RECUSA),
    "readesao": ((), RECUSA),
}

#: o que nunca muda sem termo, nem como "dado livre": nascimento, CPF e a filiação (decisão (a))
#: — o nome entra no dado livre só como grafia (decisão (b), conferida no núcleo)
CAMPOS_SO_COM_TERMO = ("data_nascimento", "vat", "gz_nome_mae", "gz_nome_pai")


class VinculoAtoTermo(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_ato_porta(self, tipo):
        """O texto da recusa de um ato que tem outra porta."""
        _ = self.env._
        return {
            "troca_pessoa": _("Mudaram dois ou mais dados de identidade da mesma pessoa: parece "
                              "OUTRA pessoa. Para trocar, use \"Pôr outra pessoa no lugar\". Se é a "
                              "mesma pessoa com o cadastro errado, fale com o gestor."),
            "cpf_titular": _("O CPF do titular não muda pela Gestão de Contratos. Fale com o "
                             "gestor."),
            "troca_convenio": _("Trocar de convênio é cancelar este contrato e fazer uma adesão "
                                "nova. Fale com o gestor."),
            "readesao": _("Quem já saiu do contrato volta por um contrato novo: use \"Contrato "
                          "novo\"."),
        }[tipo]

    @api.private
    def _gz_termos_dos_atos(self, atos):
        """[{"tipo": <efeito>, "quem": [...]}] na ordem `ORDEM_DOS_TERMOS`, um por efeito, com
        quem cada termo cita (o `quem` de cada ato, sem repetir). Levanta `UserError` para ato
        desconhecido, recusado ou incoerente (que a tabela manda assinar e veio sem assinatura)."""
        _ = self.env._
        if not isinstance(atos, (list, tuple)):
            raise UserError(_("A lista de atos da alteração está malformada."))
        termos = {}
        for ato in atos:
            tipo = ato.get("tipo") if isinstance(ato, dict) else None
            if not isinstance(tipo, str) or tipo not in TERMO_DO_ATO:
                raise UserError(_("O ato \"%s\" não tem termo conhecido: nada foi enviado. Fale "
                                  "com o gestor.", tipo if isinstance(tipo, str) else "?"))
            efeitos, regra = TERMO_DO_ATO[tipo]
            if regra == RECUSA:
                raise UserError(self._gz_ato_porta(tipo))
            if regra == SEM_TERMO:
                continue
            if ato.get("assina") is False:
                if regra != CONFORME_D2:
                    raise UserError(_("O ato \"%s\" só vale com o termo assinado pelo titular.",
                                      tipo))
                if set(ato.get("campos") or ()) & set(CAMPOS_SO_COM_TERMO):
                    raise UserError(_("Nascimento, CPF e o nome da mãe ou do pai estão no termo "
                                      "assinado: só mudam com um aditivo."))
                continue
            for efeito in efeitos:
                quem = termos.setdefault(efeito, [])
                if ato.get("quem") not in quem:
                    quem.append(ato.get("quem"))
        return [{"tipo": efeito, "quem": termos[efeito]}
                for efeito in ORDEM_DOS_TERMOS if efeito in termos]
