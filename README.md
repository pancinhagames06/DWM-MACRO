# Macro DMO — Etapas 1 e 2: farm, HP/DS, itens e assistência ao CAPTCHA (com interface)

O macro captura a janela do jogo e reconhece os monstros pela barrinha laranja sob o nome. Ele seleciona o alvo com **TAB** e só ataca depois de validar o painel do alvo. Durante o farm, acompanha o **HP e o DS do Digimon**: usa itens de recuperação em qualquer atalho da barra do jogo e troca de alvo se o HP despencar. Quando não há monstros por perto, patrulha o ninho com **W/A/S/D**.

**Toda a configuração é feita na interface**, sem editar arquivos à mão.

> Inclui a Etapa 2 (detecção do CAPTCHA, pausa segura, leitura assistida com ddddocr e retomada só com a sua autorização). **O macro não responde o CAPTCHA sozinho**: veja a seção 3d.

---

## 1. Instalação (Windows)

1. Instale o Python do **python.org** (3.10 ou mais novo; marque "Add Python to PATH"). O tkinter, usado na interface, já vem junto.
2. No PowerShell, **nesta pasta**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Abra a interface:
   ```powershell
   python main.py
   ```
   Para conhecer a interface sem o jogo: `python main.py --simulador`.

> Se o jogo roda como administrador, abra o PowerShell como administrador também. Senão o Windows bloqueia o envio de teclas.

## 1b. Executável (abrir sem VS Code)

**Uma vez só:** dê dois cliques em **`Criar executavel.bat`**, na pasta do projeto. Ele:
1. instala o PyInstaller e as dependências no seu Python;
2. inclui a leitura do CAPTCHA (ddddocr) se ela estiver instalada;
3. gera **`MacroDMO\MacroDMO.exe`**, sem janela de terminal e com ícone próprio;
4. cria o atalho **"Macro DMO" na Área de Trabalho**.

**Depois disso:**
- **Para abrir:** use o atalho da Área de Trabalho.
- **Mesmos dados da versão em Python:** a configuração, os modelos do CAPTCHA e os logs continuam em `config\`, `templates\` e `logs\` desta pasta. O que você calibrar num vale no outro.
- **Não tire o `MacroDMO.exe` da pasta `MacroDMO`:** os arquivos ao lado dele (pasta `_internal`) fazem parte do programa.
- **Atualizações do código:** rode o `Criar executavel.bat` de novo para gerar o executável atualizado.

**Sem gerar executável:** `Abrir Macro (sem executavel).bat` abre a interface direto pelo Python, também sem VS Code e sem terminal.

**Avisos:**
- **Antivírus:** alguns marcam executáveis do PyInstaller que enviam teclas como suspeitos (falso positivo). Se o seu bloquear, adicione a pasta do projeto às exceções.
- **Administrador:** se o DMO roda como administrador, abra o Macro DMO como administrador também (botão direito → Executar como administrador). Senão o Windows bloqueia o envio de teclas.
- **Erros ao abrir:** se o executável fechar com erro, aparece uma caixa de mensagem e os detalhes ficam em `logs\erro_ao_abrir.txt`.

## 2. A interface

Embaixo ficam os botões **Iniciar / Pausar / Parar**, uma faixa com o estado atual (Procurando alvo, Atacando, Patrulhando, Pausado — motivo…) e o registro de eventos. **Salvar configuração** grava em `config/config.yaml`. O Iniciar salva sozinho antes de começar.

| Aba | O que configura |
|---|---|
| **Janela e entrada** | Título da janela (lista as janelas abertas), método de captura, captura de teste, uso de imagem salva, método de envio de teclas e **Testar TAB** (comprova se o segundo plano funciona) |
| **Teclas** | TAB, ataque, W/A/S/D (aceita combinações como `ALT+1`) e os atalhos do macro (padrão: **F11** pausa/retoma, **F12** para, **Pause** emergência) |
| **HP / DS e itens** | Barra de HP e barra de DS do Digimon (região + conta-gotas + tolerância + teste com prévia), regras de itens e regras de HP em combate |
| **Alvo** | Barra de HP do painel do alvo, cores de alvos que não são monstros e **perfis de monstro** ("atacar somente alvos que correspondam a um perfil ativo") |
| **Monstros** | Modo de detecção (barrinha sob o nome ou cor do corpo), área de busca, regiões ignoradas, cores, tamanhos e **Testar detecção** |
| **Patrulha** | Raio do ninho, passos, padrão, **Medir agora** (velocidade em px por unidade) e direção de cada tecla |
| **Temporização e segurança** | Intervalos, contagem antes de iniciar, limites de TAB, falhas de captura, nível do log |

### Como calibrar uma barra (HP, DS, alvo, perfil)
1. **Selecionar região…** abre uma captura do jogo; arraste um retângulo sobre a barra e solte.
2. **Conta-gotas (+ amostra)**: clique na cor da barra. As barras do DMO têm degradê, então adicione 2–4 amostras (topo, meio, base).
3. Ajuste a **tolerância** e clique em **Testar leitura agora**. "Captura" mostra o recorte e "Pixels aceitos" mostra o que foi reconhecido.
4. Se o jogo não estiver aberto, a interface oferece abrir uma **imagem salva** (por exemplo, `calibracao/capturas`).

Os valores padrão já vêm **medidos nas suas três capturas** (1920×1057): barras do Digimon em x=100–230, y=122–133 (HP) e y=137–147 (DS), e painel do alvo em x=826, y=51, 155×19. Se mudar a resolução ou o tamanho da janela, refaça a seleção das regiões.

## 3. Uso de itens (HP e DS do Digimon)

Na aba **HP / DS e itens → Itens**, cada regra tem:
- **Barra:** `hp` (vermelha) ou `ds` (azul) do Digimon.
- **Usar quando abaixo de (%):** o limite de acionamento.
- **Atalho do item:** qualquer um dos 30 da barra do jogo: `F1`–`F10`, `ALT+1`–`ALT+0` ou `1`–`0`.
- **Recarga (s):** o tempo de recarga do item no jogo.

Você pode criar várias regras (por exemplo, poção pequena abaixo de 60% e grande abaixo de 30%). A de menor limite tem prioridade. **As duas regras padrão vêm desligadas**: marque "Ativa" e escolha o atalho onde está o seu item (na sua captura há um item com 65151 unidades no atalho **8**).

Proteções embutidas:
- **Confirmação:** o item só é usado depois de N leituras seguidas abaixo do limite.
- **Leitura duvidosa:** uma leitura de baixa confiança **nunca** usa item.
- **Intervalo:** cada regra respeita a própria recarga, e há um intervalo mínimo entre itens quaisquer.
- **Verificação de efeito:** se a barra não subir depois do uso N vezes seguidas (item acabou, atalho errado ou o jogo não recebeu a tecla), a **regra é desativada** e o motivo vai para o registro.
- **Pausa:** com o macro pausado, nenhum item é usado.

## 3b. Segundo plano (resultado no seu PC)

**O que os seus registros de 09/12 provaram:**
- **Captura em segundo plano:** funciona (PrintWindow, com o CS2 na frente).
- **TAB por PostMessage simples, sem foco:** **sem efeito** (teste das 17:40, duas vezes). Com o DMO em foco, funcionou.
- **Farm:** 33 combates com o DMO em primeiro plano (17:54–17:57). Depois que você trocou para outro jogo, **nenhum TAB teve resposta**.

Conclusão: o DMO **ignora teclas enviadas por mensagem quando não é a janela ativa**.

**O que existe agora para lidar com isso (aba Janela e entrada):**
1. **Diagnóstico de segundo plano…**: com o jogo sem foco, testa três métodos e para no primeiro que funcionar. Se algum funcionar, oferece aplicá-lo.
   - PostMessage simples.
   - PostMessage + ativação simulada: antes de cada tecla, avisa a janela de que ela "foi ativada", sem tirar o foco de quem está na frente.
   - SendMessage + ativação simulada.
2. **Se nenhum funcionar:** o DMO só aceita comandos em **primeiro plano**, e não há o que fazer por fora do jogo. Nesse caso, ligue **"Aguardar quando o jogo sair do primeiro plano"**: o macro solta as teclas e espera ao você trocar de janela, e retoma sozinho quando você volta ao DMO.
3. **Proteção automática:** se o jogo não responder a 24 TABs seguidos com monstros visíveis, o macro **pausa** e avisa (antes ele seguia "patrulhando" no vazio). O número é ajustável em Temporização e segurança.
4. **SendInput nunca digita em outra janela:** com outro programa na frente (ex.: CS2), nada é enviado.

> A **ativação simulada** pode fazer o DMO "achar" que está ativo e, por exemplo, prender ou mostrar o cursor do mouse dele, ou tocar som. Se isso atrapalhar o que você está usando na frente, volte para **PostMessage simples** e use o modo "Aguardar". Ela não mexe em nenhum outro programa.

## 3c. Modo hitkill (aba Combate)

Na maioria dos farms o monstro **morre num golpe**: a barra de HP só vai descendo enquanto a animação do ataque toca. No modo normal o macro espera a barra zerar e o painel sumir. No modo **hitkill**:

1. **Leitura rápida:** a barra do alvo é lida a cada 0,05 s.
2. **Golpe fatal:** quando ela **desce de forma contínua** (2 leituras seguidas caindo, queda total ≥ 4%), o golpe fatal acertou. O macro **aperta TAB e ataca o próximo na hora**, sem esperar a animação.
3. **Alvo morrendo:** se o TAB cair num monstro que ainda está morrendo (barra descendo), ele pula para o próximo.
4. **Monstros resistentes:** monstro que **não** morre num golpe (a barra cai um degrau e para) é atacado normalmente até morrer. Nada fica para trás pela metade.
5. **Golpe que nunca acerta:** depois de 5 ataques sem efeito (fora de alcance, bloqueado), troca de alvo.

**Medido no simulador** (12 monstros, animação de 1,5 s, golpe acertando 0,3 s após o comando, 180 s):

| Tempos | Normal | Hitkill |
|---|---|---|
| Padrão | 21 abates/min | **63 abates/min** |
| Os seus (TAB e ataque em 0,05 s) | 23 abates/min | **71 abates/min** |

**O ganho depende da densidade do ninho:** com poucos monstros (5, reaparecendo a cada 8 s, e um NPC perto atrapalhando o TAB) foi só 14,5 → 16,4 abates/min, porque o limite passa a ser o tempo para reaparecer. Com o ninho cheio, como nas suas capturas (30+ DemiMeramon), é onde o ganho de ~3× aparece.

**Monstros resistentes:** todos resistentes deram **0 trocas erradas** (69 abates no hitkill contra 34 no normal, porque ele ataca com mais frequência). Metade resistente deu 98 contra 44.

> **Ajuste no jogo real:** se monstros ficarem vivos com pouca vida depois da troca, o DMO pode estar cancelando o golpe quando o alvo muda cedo demais. Aumente "Queda mínima para considerar golpe fatal" (ex.: 30–50%) para trocar mais perto do fim da animação. O contador de abates por minuto na aba Combate ajuda a achar o melhor valor.

## 3c3. Patrulha liga/desliga (Farm → Patrulha)

Quando não há monstros por perto, você escolhe o que o macro faz:
- **"Patrulhar o ninho" desligado:** o personagem **fica parado esperando o respawn** e faz um TAB de verificação a cada 1,5 s (ajustável), sem andar. É o ideal quando as habilidades em área limpam o ninho e os monstros voltam ali mesmo.
- **"Só patrulhar depois de N s sem monstros":** com a patrulha ligada, o macro primeiro espera o respawn por N segundos e só sai andando se ninguém reaparecer.

## 3c2. Habilidades (Farm → Habilidades)

**O que faz:** usa as habilidades do Digimon (atalhos da barra) em rotação, **respeitando a recarga de cada uma**:
- **Ordem:** a primeira habilidade pronta da lista é usada; a ordem da lista é a prioridade, ajustável com ▲/▼.
- **Habilidade em área:** só é usada com pelo menos N monstros perto do personagem. A contagem é feita pelas barrinhas laranja sob os nomes.
- **DS mínimo:** abaixo dele, a habilidade não é usada. Para repor o DS, ative uma regra de DS em **HP / DS e itens → Itens**.
- **Alvo:** habilidades só disparam com um monstro validado no painel do alvo, como o ataque básico.
- **Farm só com habilidades:** com essa opção marcada, o macro nunca usa o ataque básico e espera a próxima habilidade ficar pronta.

**As 4 habilidades vêm desligadas (F1–F4).** Ative as suas e preencha **atalho** e **recarga** com os valores do jogo. A recarga é controlada por tempo, com uma folga de 0,3 s. Se a recarga informada for menor que a real, o jogo simplesmente ignora a tecla. Se for maior, a habilidade fica parada à toa.

**Medido no simulador** (14 monstros agrupados, golpe acertando ~1 s após o comando, como no seu log real; Flower Vine em área com recarga de 8 s e um golpe de alvo único com recarga de 3 s):

| Modo | Abates/min |
|---|---|
| Só ataque básico | 40,3 (mesmo ritmo do seu log real) |
| **Habilidades + ataque básico** | **52,0** (+29%) |
| Só habilidades | 34,7 (limitado pelas recargas) |

Em nenhum caso uma habilidade foi apertada durante a recarga, e o DS foi reposto com itens. O ganho cresce com o número de monstros que a habilidade em área pega de uma vez: na sua gravação, com o grupo bem juntado, foram ~65/min.

## 3c4. Modo dungeon (aba Dungeon)

Para dungeons de chefes em sequência, como a **Holy Beast Dungeon [Solo]** (Xuanwumon → Zhuqiaomon →
Baihumon → Qinglongmon). O ciclo:

1. **Chegar no chefe** — faz TAB; se nada for selecionado, segura a tecla *frente* (aba Teclas) por um
   passo e tenta de novo. O 1º chefe de cada entrada fica longe; os seguintes aparecem perto, então depois
   de vencer um chefe o macro espera parado (TAB de verificação) antes de voltar a andar.
2. **Lutar** — ataque básico + habilidades da lista (Farm → Habilidades: ex. F2 do Digimon e F5 do Tamer,
   com a recarga real). Na dungeon o macro **nunca troca de alvo no meio da luta**: o modo hitkill e as
   trocas por queda/HP baixo ficam desligados contra chefes. HP/DS ficam com as regras de Itens.
3. **Contar** — o chefe sumir com a barra baixa conta como vencido (`chefe 2/4 vencido` no registro).
4. **Re-Enter** — o macro procura a imagem do botão na tela, clica, espera a tela de carregamento passar e
   recomeça. Plano B: clicar numa posição fixa.

Configuração: abra a dungeon até a tela de conclusão e use **Capturar imagem do botão…** (arraste em volta
só do botão Re-Enter), depois **Testar clique**. Se o botão continuar na tela, o método de envio não aceita
cliques: troque em Janela e entrada. Se algo sair do esperado (chefe não encontrado após N passos, botão
que não aparece, carregamento longo demais), o macro **pausa e explica o motivo** em vez de insistir.

## 3d. Etapa 2 — CAPTCHA (aba CAPTCHA)

**Instalação do OCR (opcional):** `pip install -r requirements-ocr.txt`. Sem o OCR, a detecção e a pausa funcionam normalmente; só não aparece a leitura sugerida. A documentação do ddddocr lista suporte **até o Python 3.12**. Se a instalação falhar no seu Python 3.14, crie um ambiente com 3.12 (os comandos estão no arquivo).

**Detecção (já calibrada com o seu `captcha.png`):** o macro reconhece o desafio por **três sinais que precisam aparecer juntos e na posição certa uns em relação aos outros**:
- o texto "Please input all characters included in the picture." (âncora);
- o botão **Confirm**;
- o rótulo **Remaining Count**, sem o número, que muda.

O sinal é procurado na região central, em escalas de 0,8× a 1,25×, sem coordenadas fixas, e o desafio só conta como detectado com pelo menos 2 sinais. O texto "Please respond to question below" **não** é usado, porque é o texto provisório do campo e **some quando você digita**: se fosse sinal, o macro acharia que o desafio fechou no meio da sua resposta.

**Testar com uma imagem recortada** (como o `captcha.png`): o detector procura na imagem inteira sempre que a região de busca for pequena demais para conter o diálogo.

**Use pelo menos 2 sinais** em "Sinais concordantes exigidos". Com 1, basta o texto da pergunta para pausar o farm, e a aba CAPTCHA mostra um aviso.

Se o diálogo mudar (outra resolução, atualização do jogo), recalibre na aba CAPTCHA:
1. Capture a tela com o desafio.
2. Marque o texto da pergunta.
3. Marque o botão Confirm.
4. Marque a área dos caracteres.
5. Clique em "Testar detecção e leitura agora".

**Quando o CAPTCHA aparece:**
1. **Pausa imediata:** o ataque e a patrulha param na hora, **todas as teclas são soltas** e o estado vira `CAPTCHA_DETECTED`. Nenhuma tecla, item ou movimento é enviado enquanto o desafio estiver aberto.
2. **Registro:** o evento vai para o log, e **só o recorte do desafio** (não a tela inteira) é salvo em `logs/captcha/`.
3. **Alerta:** abre uma **janela de alerta**, por cima das outras e com som, o **botão do macro pisca na barra de tarefas** e o ícone ganha uma **barra amarela** até o desafio ser resolvido. A janela mostra o desafio, os caracteres ampliados e a **leitura sugerida pelo ddddocr**, com o nível de concordância entre as 9 variantes de pré-processamento.
4. **Sua resposta:** **você responde no jogo.** O macro não clica no campo, não digita e não clica em Confirm.
5. **Desafio fechado:** quando o desafio some, o macro confirma o desaparecimento em 3 verificações e **valida o estado do jogo** (captura ok, HP do Digimon legível). Mesmo assim **continua parado**.
6. **Retomada:** o botão **"Autorizar retomada do farm"** só fica ativo depois do passo 5. A tecla de pausar/retomar **não** tira o macro do estado de CAPTCHA. No modo `--console`, digite `retomar`.
7. **Falha de captura:** se a captura falhar nessa fase, o macro permanece pausado e mostra o erro.

**Por que não há resposta automática (seção 5 do documento):** o CAPTCHA existe para confirmar que há uma pessoa jogando. Digitar e confirmar sozinho seria contornar essa verificação, então essa parte não foi implementada. O macro faz todo o resto e chama você.

**Como a leitura é escolhida:**
- **11 variantes:** o OCR lê 11 variantes da imagem. Duas delas (**sem_linhas**) apagam o risco rosa pela cor e removem tudo que é mais fino que um traço de letra.
- **Prioridade sem riscos:** quando as duas sem riscos concordam, a leitura delas vale. No seu exemplo, o risco sobre o "I" fazia as outras variantes lerem "t" ("ctrnfb" em vez de "CIRNFB").
- **Votação:** quando as duas discordam, vale a votação ponderada, e as outras leituras aparecem como alternativas.
- **Maiúsculas:** a lista padrão de caracteres tem **só maiúsculas** (o CAPTCHA real usa maiúsculas), e há botões para trocar.
- **Diagnóstico:** o teste da aba CAPTCHA escreve no registro a leitura de cada variante.

**Atenção ao responder:**
- **Tentativas:** o diálogo mostra **"Remaining Count : 4"**, então errar consome tentativas. Confira a leitura sugerida com a imagem antes de digitar; o OCR pode errar, principalmente com `% $ @` e letras parecidas (I/l/1, O/0).
- **Tempo:** a barra amarela parece ser um temporizador. Por isso o alerta é imediato e sonoro.

## 4. Como funciona (resumo)

- **Monstros:** a barrinha laranja de HP sob cada nome tem a mesma cor em todos os monstros (DemiMeramon, Diablomon…). O detector isola trechos horizontais dessa cor com o tamanho de barra (≈51×5 px), o que separa a barra do corpo do monstro e ignora NPCs, que não têm a barra.
- **Seleção:** TAB com intervalo e limite de tentativas, seguido de captura e validação da barra do painel do alvo. Opcionalmente, o alvo também precisa bater com um perfil.
- **Ataque:** só com alvo validado. O combate termina quando a barra do alvo some por algumas capturas seguidas.
- **HP em combate:** se o HP do Digimon despencar, o macro interrompe o ataque e troca de alvo. Abaixo do mínimo, ele pausa (ou para/troca, conforme escolhido). Se a barra some logo depois de leituras baixas, isso conta como "HP quase zerado", não como "leitura ilegível".
- **Patrulha:** grade em espiral dentro do raio, com passos curtos e estimativa de posição pelo histórico de comandos e pelo deslocamento visual. Detecta colisão e volta ao centro quando a posição fica incerta.
- **Teclas presas:** nunca ficam. Todas são soltas em pausa, erro, parada e emergência, inclusive as combinações com ALT.

## 5. Primeiro uso, passo a passo

1. **Janela e entrada:** confira o título da janela (`Client Version 1.2.0(0)`) e clique em **Capturar agora**.
2. **Testar TAB (em 3 s):** durante a contagem, clique em outra janela. O registro dirá se o jogo recebeu a tecla **sem foco**. Se não recebeu, mude o envio para **SendInput** e deixe o jogo em primeiro plano enquanto o macro roda (ele não rouba o foco; só espera).
3. **HP / DS e itens:** teste as duas barras e configure e ative as regras de itens.
4. **Alvo:** selecione um monstro no jogo e teste (deve dar ALVO VÁLIDO); tire a seleção e teste de novo (deve falhar).
5. **Monstros:** clique em **Testar detecção** perto de um grupo de monstros.
6. **Patrulha:** em área aberta, clique em **Medir agora**.
7. Deixe o personagem **no centro do ninho** e clique em **Iniciar**.

> Na sua execução anterior (log de 16:41), o HP foi lido como 0% e o movimento deu "bloqueado". Era a configuração antiga, ainda não calibrada, que estava lendo a região errada. Isso foi substituído pelos padrões medidos nas capturas. O "bloqueado" também pode significar que o jogo **não recebeu W por PostMessage**: use o Testar TAB e o Medir agora para confirmar.

## 6. Testes

```powershell
python -m pytest -q                       # 174 testes
python run_simulation.py --segundos 300 --itens
python tools/calibrate.py analisar calibracao/capturas   # análise em lote das capturas
```

**Resultado aqui: 174 de 174 passaram** (inclui 11 testes de segundo plano com um jogo simulado que, como o DMO, ignora teclas sem foco).

| Grupo | O que comprova |
|---|---|
| **Capturas reais** (13) | Nas suas 3 capturas: HP/DS do Digimon lidos a 98%; barras escurecidas artificialmente a 70/40/15% lidas com erro ≤ 6 pontos; painel do alvo válido nas duas capturas com alvo e ausente na terceira; **32, 10 e 1** barrinhas de monstro detectadas, **nenhuma em NPC** |
| **Itens** (9) | Uso abaixo do limite com recarga respeitada, `ALT+3` enviado na ordem certa, nada acima do limite, regras desligadas, regra desativada após 3 usos sem efeito, leitura inválida nunca usa item, nada durante a pausa |
| **Visão** (simulador) | 4 resoluções, efeitos sem falso positivo, corpo encostado na barra, modo cor do corpo, perfis, cores inválidas, barras parciais com texto por cima, HP despencando até sumir |
| **Farm** | Os testes da seção 10 da Etapa 1 (TAB, ataque só validado, troca por HP, patrulha, raio, obstáculos, pausa, emergência, falhas de captura, sendinput sem foco) |
| **Interface** (11) | Com um tkinter simulado: as 7 abas, campos gravando a configuração (inclusive "4.0" e vírgula decimal), seleção de região e conta-gotas, regras de itens, perfis, imagem salva, configuração inválida recusada, medição de movimento, iniciar/pausar/parar com o simulador sem teclas presas, salvar ao fechar |
| **Simulação longa** | 300 s com itens: 47 monstros, 35 itens, HP final 100%, 0 ataques sem alvo. Sem itens: pausa por HP baixo aos ~59 s |

**Testes da Etapa 2 (seção 7 do documento):**

| Teste exigido | Resultado |
|---|---|
| **CAPTCHA visível no centro** | ✅ CAPTCHA real colado sobre as 3 capturas reais: 36/36 detectados, pior semelhança 0,95 |
| **Variação de resolução e escala** | ✅ escalas 0,9×/1,0×/1,15× (real) e 0,8×–1,2× em 4 resoluções (simulador); área dos caracteres no lugar certo |
| **Ruído e distorção** | ✅ diálogo semitransparente (85%), textos com `% $ @`, efeitos de combate; pré-processamento remove a maior parte dos pontos do CAPTCHA real |
| **Sem falso positivo** | ✅ 3 capturas reais sem CAPTCHA (âncora ≤ 0,48 contra limite de 0,78); um "Confirm" solto não dispara |
| **OCR incorreto ou vazio** | ✅ votação entre variantes, leitura incerta sinalizada, vazio/indisponível tratados (com OCR simulado; ddddocr real pendente) |
| **Pausa durante o desafio** | ✅ confirmado em ~1 s, nenhuma tecla depois da detecção |
| **Liberação das teclas** | ✅ nada fica pressionado, inclusive combinações com ALT |
| **Desaparecimento** | ✅ detectado, mas o macro continua parado |
| **Retomada segura** | ✅ autorização antes de fechar = recusada; depois de fechar e validar = retoma e volta a farmar |
| **Falha de captura** | ✅ permanece pausado e ignora a autorização durante a falha |
| **Interface** | ✅ calibração marcando no seletor, teste, alerta, botão bloqueado até fechar, retomada |

**Pendente de validação no seu PC:**
- **Leitura do ddddocr no CAPTCHA real.** O ddddocr não pôde ser instalado aqui, então a leitura foi testada com um OCR simulado. Rode "Testar detecção e leitura agora" com um `captcha.png` e compare.
- **Detecção com um CAPTCHA aparecendo ao vivo** no jogo (aqui ele foi colado sobre capturas reais).
- **Aparência da interface.** Os testes cobrem a lógica com um tkinter simulado, porque aqui não há tela. A primeira abertura no Windows é o teste real do visual.
- **Se o DMO aceita teclas sem foco** (PostMessage), e especialmente **ALT+número** por PostMessage. Jogos que leem o estado real do teclado podem não ver o ALT; nesse caso use SendInput com o jogo em foco, ou prefira atalhos `1`–`0`/`F1`–`F10` para os itens.
- **Leitura de barras parcialmente vazias reais.** Nas capturas as barras estavam cheias; o vazio foi simulado escurecendo a barra. Confira com o "Testar leitura" quando o Digimon estiver ferido.
- **Velocidade e direção do movimento** (botão Medir agora).

## 7. Limitações conhecidas

- **Resolução:** as regiões são relativas ao tamanho da janela, mas a interface do DMO tem tamanho fixo em pixels. Se mudar a resolução, selecione as regiões de novo (é um clique e um arraste).
- **Distância:** monstros longe demais não mostram a barrinha sob o nome. O macro também usa o TAB como sonda e patrulha para se aproximar.
- **Perfis por cor:** distinguem monstros só se a região escolhida tiver cores diferentes entre eles.
- **Sem fuga:** o macro não foge nem desvia de perigo. Com HP baixo ele pausa, para ou troca de alvo; os itens são a forma de recuperação.
- **Janela minimizada:** a captura falha. Com PrintWindow, a janela pode ficar coberta, mas não minimizada.
- **Termos do jogo:** automação pode violar os termos de uso e levar a punição da conta.

## 8. Estrutura

```
main.py                  abre a interface (--simulador, --console)
run_simulation.py        farm contra o jogo simulado, com resumo
config/config.yaml       gravado pela interface
dmo_macro/
  gui/app.py             janela e abas
  gui/widgets.py         editor de região + cores, campos, tema escuro
  gui/picker.py          seleção de região / conta-gotas sobre a captura
  gui/services.py        captura, testes, execução do farm em thread (sem tkinter)
  farm.py                máquina de estados
  items.py               uso de itens de HP/DS
  navigation.py          posição e patrulha
  input_backend.py       PostMessage / SendInput, combinações, liberação garantida
  vision/                cores (amostras + tolerância), barras, alvo, monstros, HP, movimento
  sim/game.py            jogo sintético dos testes
tools/                   análise em lote, teste de segundo plano por linha de comando
tests/                   155 testes (incl. CAPTCHA real, capturas reais, interface e segundo plano)
dmo_macro/diagnostics.py diagnóstico de segundo plano
dmo_macro/captcha/       Etapa 2: detector.py (sinais), ocr.py (ddddocr + pré-processamento)
dmo_macro/gui/captcha_ui.py  aba CAPTCHA e janela de alerta
templates/captcha/       modelos recortados do captcha.png real
```
