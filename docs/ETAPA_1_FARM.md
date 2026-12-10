# Etapa 1 — Sistema de farm e combate

## 1. Objetivo

Desenvolver o sistema de farm automático em uma região delimitada ("ninho"), capaz de selecionar Digimons, atacar, identificar situações em que seja necessário trocar de alvo e movimentar o personagem para procurar outros monstros dentro do ninho.

A etapa deve resultar em uma versão funcional e testável antes de iniciar qualquer trabalho da Etapa 2.

## 2. Atalhos iniciais

| Ação | Tecla |
|---|---|
| Selecionar/trocar alvo | `TAB` |
| Atacar | `1` |
| Mover para frente | `W` |
| Mover para trás | `S` |
| Mover para esquerda | `A` |
| Mover para direita | `D` |

Todos os atalhos deverão ser configuráveis.

## 3. Referências e premissas visuais

Considerar as referências fornecidas para o projeto:
- Vídeo de aproximadamente 55 segundos mostrando o personagem farmando um grupo de Digimons.
- A câmera acompanha o personagem, portanto coordenadas absolutas da tela não são referências estáveis para navegação.
- Há vários monstros concentrados em uma região relativamente pequena.
- O personagem permanece nas proximidades do grupo e muda de posição durante o combate.
- O reconhecimento deve tolerar efeitos de combate, sobreposição de personagens e mudanças de câmera.

O vídeo não determina coordenadas exatas, velocidade de movimento, alcance do TAB ou limites geométricos do ninho. Esses parâmetros precisam ser calibrados em testes no ambiente real.

## 4. Captura e reconhecimento visual de monstros

Criar um módulo responsável por identificar monstros na imagem capturada do jogo.

Requisitos:
- Detectar possíveis Digimons na região de farm.
- Diferenciar monstros de cenário, efeitos visuais, personagens e interface.
- Utilizar características visuais consistentes, como aparência, silhueta, cores e regiões de interesse.
- Acompanhar candidatos entre capturas consecutivas para evitar contar o mesmo monstro como vários alvos.
- Atribuir nível de confiança às detecções e descartar as de confiança insuficiente.
- Tolerar parcialmente efeitos de ataque, sobreposição de modelos e mudanças de câmera.
- Não depender exclusivamente de coordenadas fixas da tela.

Começar com uma abordagem visual simples e mensurável. Se a variedade de monstros ou os efeitos impedirem identificação confiável, avaliar a criação de um conjunto de imagens anotadas e o treinamento/ajuste de um detector específico.

## 5. Seleção de alvo com TAB

Implementar o seguinte fluxo:

1. Verificar se existe um alvo válido identificado visualmente.
2. Pressionar `TAB` para selecionar ou alternar o alvo.
3. Capturar uma nova imagem após a seleção.
4. Verificar se o alvo selecionado corresponde a um monstro válido.
5. Se não corresponder, repetir a tentativa respeitando um limite configurável.
6. Se não houver alvo válido após as tentativas, encaminhar o personagem para a rotina de busca e movimentação.

Não pressionar TAB continuamente sem controle. Cada tentativa deve ter intervalo, limite e validação.

## 6. Combate automático

Quando houver um alvo validado:

1. Executar o ataque utilizando a tecla `1`.
2. Acompanhar o combate por capturas periódicas.
3. Verificar se o alvo continua válido e se o personagem permanece em condição de combate.
4. Detectar sinais de encerramento do combate, como desaparecimento do alvo ou mudança visual compatível com derrota.
5. Após o encerramento, procurar e selecionar outro alvo.

A frequência de captura e os intervalos entre comandos deverão ser configuráveis e calibrados em testes.

## 7. Validação de HP do personagem

Criar um módulo para acompanhar visualmente o HP do personagem.

Requisitos:
- Localizar a barra de HP na interface.
- Estimar o percentual de HP pela região preenchida da barra.
- Manter uma leitura anterior para identificar variações.
- Definir limite mínimo configurável e margem de segurança.
- Identificar quedas relevantes de HP durante o combate.

**Regra de troca de alvo:** quando a validação indicar uma queda de HP que ultrapasse o limite configurado, interromper a sequência atual de ataque, tentar selecionar outro monstro com TAB e validar o novo alvo antes de retomar o ataque.

Não acionar a troca por pequenas oscilações de leitura. Aplicar suavização temporal e confirmação em mais de uma captura para reduzir falsos positivos.

O comportamento deve ser parametrizável, pois a perda de HP pode ocorrer por diferentes motivos e nem sempre significa que o alvo atual seja inadequado.

## 8. Movimentação e busca dentro do ninho

### 8.1 Estratégia

Implementar uma rotina de patrulha em área delimitada, utilizando `W`, `A`, `S` e `D`.

A estratégia deverá:
- Criar um ponto de referência inicial do personagem.
- Definir uma região permitida ao redor desse ponto.
- Percorrer posições próximas por segmentos curtos, em vez de manter uma tecla pressionada por longos períodos.
- Alternar direções para cobrir a área de forma organizada.
- Fazer novas tentativas de TAB após cada deslocamento ou trecho de patrulha.
- Interromper a movimentação assim que um alvo válido for encontrado.
- Retomar a patrulha quando não houver alvos disponíveis.

### 8.2 Limite do ninho

A movimentação deverá respeitar um raio ou região máxima configurável.

Como a câmera acompanha o personagem, não utilizar deslocamentos fixos na tela como única referência. Combinar:
- histórico dos comandos de movimento enviados;
- observação visual do cenário e de referências relativamente estáveis;
- estimativa de deslocamento entre capturas;
- detecção de aproximação do limite estimado.

Quando a estimativa de posição estiver incerta, reduzir a duração dos comandos e retornar gradualmente à região de referência, em vez de continuar avançando.

Calibrar no jogo. Não assumir que uma duração fixa de tecla corresponde sempre à mesma distância: colisões, animações, obstáculos e mudanças de direção podem alterar o deslocamento.

### 8.3 Padrão de patrulha

Começar com um padrão simples de varredura, formado por pequenos deslocamentos em direções alternadas. Após validar o comportamento, ajustar o padrão para cobrir melhor a concentração de monstros observada no vídeo.

Evitar movimentos aleatórios sem memória de posição, pois podem provocar repetição de trajetos e perda de cobertura.

## 9. Máquina de estados do farm

Implementar uma máquina de estados para impedir que combate, busca e movimentação sejam executados ao mesmo tempo de maneira conflitante.

Estados sugeridos:
- `INITIALIZING`: inicialização e validação da janela do jogo.
- `SEARCHING_TARGET`: procurando um monstro.
- `SELECTING_TARGET`: executando TAB e validando a seleção.
- `ATTACKING`: atacando o alvo validado.
- `CHECKING_HP`: verificando o estado do HP.
- `PATROLLING`: movimentando-se dentro do ninho.
- `PAUSED`: macro pausado.
- `ERROR`: erro que exige interrupção ou recuperação controlada.
- `STOPPED`: macro encerrado.

As transições deverão ocorrer somente após validações explícitas.

## 10. Testes específicos da Etapa 1

Executar e registrar os resultados de:
- captura da janela do jogo em diferentes resoluções;
- reconhecimento de monstros com diferentes efeitos visuais;
- validação de seleção por TAB;
- confirmação de que o ataque só ocorre com alvo validado;
- simulação de perda de HP e verificação da troca de alvo;
- cenário sem monstros próximos;
- patrulha com deslocamentos curtos;
- verificação de retorno ao limite da região;
- testes com obstáculos e colisões;
- pausa, retomada, erro de captura e parada de emergência;
- uso do computador enquanto o macro está ativo e teste de segundo plano.

## 11. Critérios de conclusão

A Etapa 1 será considerada concluída quando:
- o macro capturar e analisar a imagem do jogo;
- identificar candidatos a monstros com confiança mensurável;
- utilizar TAB e validar se um alvo foi selecionado;
- atacar com a tecla `1` somente após validar o alvo;
- detectar variações de HP e executar a regra de troca configurada;
- perceber quando não há alvos disponíveis;
- executar patrulha com W/A/S/D dentro da região configurada;
- interromper a patrulha quando encontrar um alvo válido;
- não manter teclas pressionadas após pausa, erro ou encerramento;
- possuir logs e parâmetros configuráveis;
- ter sido testado quanto à execução em segundo plano, com limitações documentadas.

## 12. Entrega obrigatória

Disponibilizar uma versão completa e executável do macro de farm, contendo:
- código-fonte dos módulos implementados;
- arquivo de dependências;
- configurações editáveis;
- instruções de instalação e execução;
- instruções para calibrar a área do ninho e os parâmetros de reconhecimento;
- resultados dos testes e limitações conhecidas.

Ao finalizar, perguntar exatamente:

**"O passo 1 está pronto. Deseja continuar para o passo 2, de detecção e assistência ao CAPTCHA?"**

Aguardar a confirmação antes de iniciar a Etapa 2.
