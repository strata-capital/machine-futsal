# Machine futsal
Strata Sports — vencedor no tempo regulamentar (empate = derrota da seleção).
Modelo inicial, parâmetros provisórios. Sem odds nem carteiras financeiras.

- Daily causal, liquidação e ledger imutável canónico da Tennis.
- Calibração por competição: holdout temporal, Brier e log loss; identidade sem evidência.
- Persistência privada HF com parent_commit; projeção Supabase e diagnósticos; jobs CircleCI daily/settlement.
- CI com cobertura mínima de 90%; probe externo read-only, sem persistir previsões.

Local: `python -m machine daily --ledger private/ledger.jsonl` / `settlement`.
Runtime: `python -m machine daily --production` / `settlement`, contexto strata-runtime.

## Estado de certificação
Não há certificação de produção. Validar disponibilidade e termos da fonte, cobertura, regras de competição e correspondência de mercado. 
A ligação CircleCI, datasets HF, agendamentos, catálogo, SCBM, Investments e portal ainda não certificados.
Previsões calculadas mas rejeitadas pelo limiar são arquivadas no ledger como evidência científica, resolvidas no settlement e utilizadas na calibração temporal sem gerar publicações ou posições. Abstenções sem previsão calculável não recebem probabilidades fictícias. Evolução científica com inputs pré-jogo imutáveis, comparação prospetiva de janelas 12/6 no mesmo mercado e linha, promoção/reversão emparelhada por dias e catálogo/propostas SCBM com replay. Sem evidência suficiente, não há promoção. Não ativar o circuito comercial até verificar a integridade da integração.

Fonte oficial FPF integrada para cinco competições nacionais seniores de futsal de 2026/27; IDs de equipa por competição e nomes exatos, jornadas e resultados. Os identificadores são descobertos no índice oficial por nome e época; a identidade histórica preserva a época original para liquidação após a transição. Não se presume cobertura mundial.

A aquisição tenta a fonte oficial portuguesa e o calendário internacional existente, sem filtro geográfico. A cobertura efetiva depende da disponibilidade e da integridade das respostas (não se presume acesso ao SofaScore). Erros de qualquer fonte degradam o Daily; são preservados os jogos válidos da outra fonte. A FPF consulta todas as jornadas para incluir adiamentos; o histórico considera resultados disponíveis desde setembro. A deduplicação entre fontes é conservadora, por nomes normalizados e horário, e não certifica aliases não verificados. Diagnósticos registam aquisição, elegibilidade, análise, publicação, competições e fontes. A certificação internacional, odds e integração comercial continuam dependentes de evidência real.

Adaptador adicional RFEF Liga Prime (Torneio Apertura): calendário oficial completo, fuso Madrid, histórico da época e liquidação por identidade da jornada/equipas. A estrutura HTML e o acesso de produção necessitam validação externa; restantes fases, ligas, seleções e torneios dependem de fontes certificadas. Nenhuma previsão ou resultado é inventado em caso de falha.

Adaptador adicional para a fase regular da Futsal Ekstraklasa polaca (fonte oficial); resultados com relatório e jogos com horário confirmado. A validação externa é obrigatória, e a indisponibilidade da fonte internacional genérica continua a degradar a execução. Datas explicitamente por designar sem resultado não são previsões; formatos desconhecidos continuam a gerar erro com evidência específica.
