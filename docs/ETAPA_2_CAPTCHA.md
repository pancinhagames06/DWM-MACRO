# Etapa 2 — Detecção e assistência ao CAPTCHA com ddddocr

## 1. Objetivo

Detectar quando o CAPTCHA apresentado no centro da tela aparecer e responder por meio da biblioteca `ddddocr`. Lembrando que o CAPTCHA pode ter caracteres especiais como, %, $, @, caracteres normais e números 

A referência fornecida mostra um desafio clássico de texto distorcido, com uma área contendo caracteres, o campo com o texto "Please respond to question below" e um botão "Confirm".

## 2. Detecção do CAPTCHA

Criar um módulo responsável por identificar a presença do CAPTCHA.

Requisitos:
- Monitorar a imagem capturada do jogo.
- Identificar elementos visuais característicos do desafio.
- Considerar a região central da tela como região inicial de busca, conforme a imagem de referência.
- Validar a detecção por mais de um sinal visual, evitando confundir janelas ou mensagens comuns com o CAPTCHA.
- Registrar a imagem detectada para diagnóstico, respeitando a privacidade do usuário.
- Não depender exclusivamente de coordenadas absolutas, pois a resolução e o tamanho da janela podem variar.

## 3. Pausa segura do farm

Ao detectar um CAPTCHA:

1. Interromper imediatamente a rotina de ataque e patrulha.
2. Liberar todas as teclas que estiverem pressionadas.
3. Alterar o estado do macro para `CAPTCHA_DETECTED`.
4. Registrar o evento.
5. Manter o farm pausado até que o desafio tenha sido tratado e o usuário autorize a retomada.

O macro não deverá continuar atacando ou movimentando o personagem enquanto o desafio estiver aberto.

## 4. Reconhecimento com ddddocr

Utilizar a biblioteca `ddddocr` para processar uma imagem do CAPTCHA e apresentar uma resposta.

Fluxo técnico:
1. Capturar a região do desafio.
2. Recortar a área que contém os caracteres.
3. Aplicar pré-processamento com OpenCV quando necessário:
   - conversão para escala de cinza;
   - ajuste de contraste;
   - redução de ruído;
   - redimensionamento proporcional;
   - testes de limiarização, quando úteis.
4. Enviar a imagem processada ao reconhecedor `ddddocr`.
5. Apresentar o resultado ao módulo de confirmação.

O módulo deve permitir inspecionar a imagem recortada e o resultado do OCR para facilitar diagnóstico e calibração.

## 5. Inserção e confirmação do resultado do CAPTCHA

1. Selecionar o campo "Please respond to question below" com um clique no centro dele.
2. Inserir a resposta do CAPTCHA vinda do módulo de reconhecimento com ddddocr.
3. Clicar no botão "Confirm".

## 6. Retomada do farm

- Detectar o desaparecimento do CAPTCHA.
- Não retomar o farm apenas porque a janela do CAPTCHA desapareceu.
- Validar o estado do jogo e exigir autorização do usuário antes da retomada.
- Em caso de falha de captura ou estado desconhecido, permanecer pausado e informar o erro.

## 7. Testes específicos da Etapa 2

Executar e registrar os resultados de:
- CAPTCHA visível no centro da tela;
- variação de resolução e escala da janela;
- CAPTCHA com ruído e distorção;
- resultado de OCR incorreto ou vazio;
- pausa do farm durante o desafio;
- liberação de todas as teclas;
- desaparecimento do CAPTCHA;
- retomada segura do farm somente após validação e autorização;
- falha de captura durante a verificação.

## 8. Critérios de conclusão

A Etapa 2 será considerada concluída quando:
- o sistema detectar o CAPTCHA de referência em condições de teste;
- o farm for pausado imediatamente após a detecção;
- todas as teclas forem liberadas;
- a região de caracteres for recortada corretamente;
- o `ddddocr` produzir e apresentar uma leitura quando conseguir reconhecer o texto;
- o módulo de inserção e confirmação do CAPTCHA enviar corretamente a resposta.
- o macro identificar o desaparecimento do CAPTCHA;
- a retomada do macro exigir validação do estado do jogo e autorização do usuário.

## 8. Entrega obrigatória

Disponibilizar uma versão completa e executável contendo:
- todos os módulos da Etapa 1;
- módulo de detecção do CAPTCHA;
- integração com `ddddocr`;
- pré-processamento de imagem;
- confirmação automática do CAPTCHA
- pausa e retomada segura do farm;
- instruções de instalação, configuração e teste;
- exemplos de logs e limitações conhecidas.

Ao finalizar, perguntar exatamente:

**"O passo 2 está pronto. Deseja continuar para uma etapa adicional de melhorias e calibração?"**

Não iniciar melhorias adicionais sem confirmação.
