# Machine futsal

Modelo analítico inicial de Strata Sports: vencedor no tempo regulamentar (empate = derrota da seleção). Parâmetros iniciais não validados. Fonte pública SofaScore, disponibilidade e autorização de utilização em produção por verificar. Sem odds nem carteiras financeiras.

## Executar localmente

`python -m machine daily --ledger private/ledger.jsonl`

`python -m machine settlement --ledger private/ledger.jsonl`

O ledger é imutável; guardar o ficheiro entre execuções. Testes: `python -m pytest --cov=machine --cov-fail-under=90`.

## Limitações por resolver antes de ativação comercial

- Validar fonte real e termos de utilização; cobertura das competições e formatos. 
- Integração HF/Supabase, catálogo, SCBM, Investments, portal e CircleCI ainda não certificada.
- Calibração e evolução científica ainda por implementar; scoreboard Brier e acerto disponíveis.
- Sem ativação de agendamentos ou operações financeiras nesta revisão.

Ledger canónico reaproveitado de Machine Tennis (953af775a40b551e94949c5832ba20ff18efcdbf).
