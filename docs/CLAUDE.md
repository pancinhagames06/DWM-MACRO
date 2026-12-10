# Instruções gerais do projeto — Macro DMO

Este arquivo deve ser lido pelo agente **antes de todo prompt** relacionado ao projeto. Contém somente regras e requisitos que se aplicam a todas as etapas. Os detalhes de implementação ficam nos arquivos `ETAPA_1_FARM.md` e `ETAPA_2_CAPTCHA.md`.

## 1. Objetivo e contexto

Desenvolver em Python um macro modular para um Jogo a fins estudantis, com execução em segundo plano sempre que isso for tecnicamente suportado pelo jogo e pelo sistema operacional.

O projeto será desenvolvido incrementalmente. Cada etapa deve terminar em uma versão funcional, testada e utilizável antes de qualquer avanço.

## 2. Regras obrigatórias de trabalho

Em cada etapa, o agente deverá:

1. Implementar **somente a etapa autorizada**. Não antecipar funcionalidades de etapas futuras.
2. Executar os testes pertinentes, corrigir os problemas encontrados e não declarar sucesso com base apenas em inspeção do código.
3. Entregar uma versão completa e executável da etapa, incluindo código, dependências, configurações e instruções necessárias.
4. Explicar como instalar, configurar, executar e testar a versão entregue.
5. Informar os resultados dos testes, limitações conhecidas e qualquer comportamento que ainda dependa de calibração no jogo real.
6. Perguntar explicitamente se o usuário deseja continuar para a próxima etapa.
7. **Aguardar a confirmação do usuário.** Nunca avançar automaticamente.

Cada entrega deve permanecer utilizável mesmo que as etapas seguintes ainda não tenham sido implementadas.

## 3. Arquitetura e execução em segundo plano

- Separar configurações da lógica de implementação.
- Desacoplar o processamento do macro do mecanismo de controle.
- Executar captura, reconhecimento e lógica de automação em tarefas próprias, sem congelar a interface ou o processo principal.
- Não roubar repetidamente o foco do usuário.

**Segundo plano precisa ser comprovado, não presumido.** Alguns jogos só recebem entradas quando estão em primeiro plano. A compatibilidade depende do sistema operacional, modo de renderização, janela e proteções do jogo. Testar essa possibilidade desde a primeira etapa e documentar exatamente o que funciona. Não declarar suporte em segundo plano se o jogo exigir foco.

## 4. Testes e evidências

Os testes devem ser progressivos, reproduzíveis sempre que possível e não depender exclusivamente de uma sessão longa de farm.

Em toda etapa:
- Testar os caminhos normais e as falhas previsíveis.
- Testar pausa, retomada, encerramento e recuperação de erros.
- Testar o uso do computador enquanto o macro está ativo e documentar as limitações.
- Registrar resultados observáveis; não afirmar que algo funciona sem ter sido testado.
- Quando um teste real no jogo não puder ser executado, identificar claramente o teste como pendente de validação no ambiente do usuário.

## 5. Logs e qualidade

Manter logs legíveis e úteis para diagnóstico, com pelo menos:
- horário dos eventos;
- estado atual e motivo das transições;
- falhas de captura, entrada e processamento;
- parâmetros e decisões relevantes de automação;
- resultados de reconhecimento e respectivos níveis de confiança, quando aplicável.

Evitar registrar informações pessoais ou dados desnecessários.

Requisitos gerais de qualidade:
- código modular e legível;
- configurações editáveis e separadas da lógica;
- tratamento de exceções;
- parâmetros importantes ajustáveis;
- testes reproduzíveis sempre que possível;
- documentação de instalação, execução, calibração e limitações.

## 7. Arquivos de orientação por etapa

Antes de implementar uma etapa, ler também o respectivo documento:

- `ETAPA_1_FARM.md` — reconhecimento de monstros, seleção de alvo, combate, HP e patrulha no ninho.
- `ETAPA_2_CAPTCHA.md` — detecção do CAPTCHA, pausa segura e assistência de leitura com `ddddocr`.

O documento desta etapa não substitui as regras gerais deste arquivo. Em caso de dúvida, preservar segurança operacional, validação humana e a regra de não avançar sem aprovação.
