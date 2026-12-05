# Plan de Fábula: mecánicas de juego

> Lo que estamos planeando y aún no está hecho. Lo ya construido está en [`NOTAS_DEV.md`](NOTAS_DEV.md).
> Última revisión: 29 de noviembre de 2026 (tras la v0.5.0).
>
> **Inspiración:** los juegos de rol en solitario y los que usan cartas de tarot.

Cada apartado indica su estado:
- ✅ **Decidido**: lo acordamos así.
- 💡 **Propuesta**: mi propuesta, pendiente de tu visto bueno.
- ❓ **Por decidir**: preguntas abiertas.

---

## 0. Principios que no cambian

1. **Python lleva el azar y las cuentas; la IA solo narra e interpreta.** El modelo nunca saca cartas ni decide números. Así el azar es de verdad y la IA no hace trampas ni repite sus tópicos.
2. **Al narrador le llegan palabras, no números.** «Recela de ti», no «confianza 3».
3. **Pocos tokens:** cada mecánica nueva añade como mucho una o dos líneas al narrador.
4. **Todo es visible y editable:** las cartas, las tiradas y las fichas se ven en el chat y en el panel, y se guardan en archivos `.md` y en `estado.json`.
5. **Español de España** en todo lo que escribe la IA.
6. **Todo se puede desactivar:** una casilla «Con mecánicas de juego» / «Solo narración» en el formulario, para quien solo quiera leer.
7. **Ideas, no textos:** tomamos ideas de otros juegos, pero las descripciones de las cartas y las reglas las escribimos nosotros. Los significados tradicionales del tarot y sus ilustraciones clásicas de 1909 son de dominio público.

---

## 1. La baraja (base de todo lo demás)

✅ **Dos mazos**, barajados para cada partida y guardados en `estado.json`:

| Mazo | Cartas | Para qué sirve |
|---|---|---|
| **Números** | Una copia de las 40 cartas numeradas, del As al 10 de los cuatro palos | **Resolver acciones** (pruebas) y la **Influencia** |
| **Visiones** | La baraja entera: 22 Arcanos Mayores, 16 figuras y 40 numeradas (78 cartas) | **La historia**: crear el mundo, giros, presagios, personajes |

- Cada mazo tiene su **descarte**. Una carta no vuelve a salir hasta que se agota el mazo y se baraja el descarte.
- ⚠️ **Para la fase B:** ahora `draw()` manda la carta al descarte en cuanto se roba. Con cartas en la mano o de Influencia, deben ir al descarte **solo al jugarse**; si no, al barajar el descarte podrían salir repetidas mientras las tienes.
- **Orientación:** cada carta de Visión sale **del derecho o invertida**, y la invertida da la vuelta a su sentido.
- **Datos de cada carta** (`models/tarot.py`): nombre en español, palo, valor y 3-4 palabras clave del derecho y otras 3-4 invertida. Las numeradas combinan la numerología de su valor con el ámbito del palo.
- **Qué significa cada palo:**

| Palo | Ámbito |
|---|---|
| **Espadas** (aire) | La mente, la resolución y el conflicto: pensar, decidir, enfrentarse |
| **Bastos** (fuego) | El cuerpo, la fuerza y la acción: actuar, arriesgar, aguantar, las manos |
| **Copas** (agua) | Las emociones y los vínculos: consolar, seducir, convencer |
| **Oros** (tierra) | Lo material y el saber práctico: el oficio, la técnica, el dinero |
| **Arcanos Mayores** | El destino: revelaciones, giros, lo trascendente |

---

## 2. La adivinación del mundo (crear la historia)

✅ Al pulsar «Crear mundo», Fábula hace un **ritual de tirada** con el mazo de Visiones y Gemma interpreta cada carta en su posición. **Sustituye a los «ingredientes al azar»**, porque cumple su misma función con más riqueza.

| Posición | Pregunta |
|---|---|
| 1 | ¿Cómo está el mundo? (✅ ya existe en la ficha del mundo) |
| 2 | Amenaza vigente |
| 3 | Amenaza al acecho: ¿qué pasará si no intervienes? |
| 4 | Rostro que se aprovecha de la amenaza vigente: tu adversario |
| 5 | Rostro que se beneficiaría de lo que acecha |
| 6 | Rostro que intenta cambiar las cosas |
| 7 | Interés romántico (si hay romance) |
| 8 | El objetivo de la misión |
| 9 | El primer paso: una pista o la primera escena |

- **Frase resumen:** *«Te enfrentas a [adversario], cuyos planes provocarán [lo que está en juego]. Debes ir a [primer paso] para descubrir cómo [objetivo].»*
- **Vista previa:** las cartas que salieron, cada una en su posición, junto al mundo resultante. «Otro mundo» vuelve a tirar.
- ❌ **Carta aclaratoria:** descartada. Gemma rehacía el mundo entero aunque cambiara una sola carta; basta con «Otro mundo», que vuelve a tirar todas.
- Las respuestas que escribas en «Diseña tú el mundo» **tienen prioridad**: esa posición no saca carta.
- **Una carta boca abajo para cada paso de la aventura** (prólogo, misión, cada lugar, la amenaza que despierta, el clímax), como un mapa simbólico. Cada una se **revela al llegar a su paso** y le marca el tono al narrador.

---

## 3. Tu personaje: aptitudes, Definidores y habilidad especial

### 3.1 Aptitudes
- ✅ **Una aptitud por palo, con nombre fijo** (más claro para el jugador y para el árbitro, y la IA no se lía):

| Palo | Aptitud | Abarca |
|---|---|---|
| ♠ Espadas | **Ingenio** | Resolución, inteligencia |
| ♣ Bastos | **Vigor** | Fuerza, agilidad, habilidad manual |
| ♥ Copas | **Empatía** | Carisma, persuasión, entender a la gente |
| ♦ Oros | **Saber** | Conocimientos prácticos, oficio |

- ✅ **Reparto:** 4 puntos (0 a 3 en cada una). Lo propone la IA según tu personaje y lo cambias en la vista previa.
- ✅ **Especialidad:** cada aptitud tiene una descripción opcional que escribes tú («Vigor: sobre todo con las manos, forzar cerraduras»). Da color y el árbitro la tiene en cuenta.
- ~~Nombres según la historia~~: se probó, pero Gemma mezclaba los palos y los nombres eran confusos.

### 3.2 Definidores y aspecto
- ✅ **Tres Definidores**, frases cortas con dos caras, que **sustituyen al campo «¿Quién eres?»**. No van en el formulario: la IA los propone con el mundo y se cambian en la vista previa («Tu personaje»):

| Definidor | Para qué sirve | Ejemplo |
|---|---|---|
| **Lo que eres** (tu oficio o tu don) | Ventaja cuando lo usas; el As de tipo A se apoya en él | «Contrabandista de los muelles: conozco cada escondite… y cada guardia me conoce a mí» |
| **Lo que te pesa** (tu pasado o tu herida) | La fuente principal de complicaciones (con las que recuperas Influencia) y de tramas del pasado | «Delaté a mi hermano para salvarme» |
| **Lo que buscas** (tu deseo) | Dilemas y tentaciones: el narrador lo pone a prueba | «Comprar mi libertad antes del invierno» |

- ✅ **Aspecto físico:** un campo corto y opcional, solo descriptivo, para que el narrador pueda aludir a él («Pelo rapado y una cicatriz en la ceja»). No tiene efecto en las mecánicas.
- ✅ **Todo es opcional:** si dejas los Definidores vacíos, los propone la IA a partir del tipo de historia; el aspecto, si lo dejas vacío, no se inventa.
- **Para qué sirven los Definidores:**
  - A favor: si uno encaja con lo que intentas, puedes **gastar Influencia** para tener ventaja (ver 3.4).
  - En contra: Fábula puede proponerte que uno **te complique** las cosas, sobre todo «Lo que te pesa». Si lo aceptas, recuperas Influencia (ver 3.4).
  - El narrador los recibe, junto con el aspecto, en la ficha del protagonista.
- Se descartaron el físico y el carácter como Definidores aparte: casi nunca deciden una prueba ni una complicación.

### 3.3 Habilidad especial: los Ases en la manga
Dos tipos:

| Tipo | Cómo es | 💡 En Fábula |
|---|---|---|
| **A: ventaja en una situación** | «Definidor + un elemento»: cuando se da esa combinación, tienes ventaja sin gastar nada. Ejemplo: «Soy la piloto más rápida *cuando conduzco mi moto*». | Cuando la situación encaja (lo decide el árbitro), **robas una carta más** en la prueba, gratis. |
| **B: golpe de suerte, una vez por partida** | «Como [Definidor], una vez por partida [algo extraordinario]». | Un botón **«Usar mi as»**, una sola vez por partida: la prueba es un **éxito total**, o el narrador introduce ese suceso extraordinario. Después se tacha. |

- ✅ **Cuántos tienes:** uno de cada tipo, apoyados normalmente en «Lo que eres». Los propone la IA al crear el mundo, a partir de tus Definidores, y los cambias en «Tu personaje» de la vista previa.
- ✅ **Los dos desde el principio.**
- ✅ **El de tipo B, una vez por aventura** (no por partida): con «Otra aventura», las partidas pueden ser largas. Botón «Usar mi as»: en una prueba, éxito total; fuera de ella, el narrador introduce el suceso extraordinario. Después se tacha hasta la siguiente aventura.
- ✅ **Se ven** en tu ficha y en la fila de encima de la caja de escribir; el de tipo A se avisa en la prueba cuando el árbitro ve que encaja.

### 3.4 Influencia
- ✅ Se llama **Influencia**.
- 💡 **La Influencia son cartas:** empiezas con **3 cartas de Números** que solo ves tú, en tu ficha. Cada carta sirve para una de estas tres cosas:
  1. **Salvar una prueba:** juegas una carta de Influencia en lugar de una de tu mano.
  2. **Ventaja con un Definidor:** la gastas para robar una carta más en una prueba en la que encaja un Definidor.
  3. **Añadir un hecho a la historia:** la gastas y escribes algo que el narrador debe aceptar como cierto («Ese guardia es mi antiguo amante»).
- **Recuperarla:** aceptando una complicación que venga de un Definidor (normalmente «Lo que te pesa»), o al sufrir una consecuencia. Robas una carta nueva, sin pasar de 3.
- ✅ **Adelantado en la B2/B3:** las 3 cartas, visibles encima de la caja de escribir y en el panel, y el uso 1 (salvar una prueba). Se recupera una al recibir una consecuencia.
- ✅ **Decidido para la fase C** (pendiente de hacer):
  - **Qué carta se gasta** para la ventaja o para un hecho: **la eliges tú**, pinchándola (las altas valen más para salvar pruebas).
  - **Ventaja con un Definidor:** si el árbitro ve que encaja, en la mano aparece «Robar una más (gastas 1 Influencia)».
  - **Añadir un hecho:** un botón junto a la caja de escribir; el narrador lo acepta como cierto y queda en la crónica. **Límite:** no puede resolver la misión de golpe («el villano muere» no vale); si se pasa, el narrador lo acepta a medias.
  - **Complicaciones de «Lo que te pesa»:** Fábula las propone **solo si te falta Influencia y como mucho una vez cada 5 turnos**; siempre puedes rechazarlas. Si aceptas, el narrador la mete y recuperas una carta.

### 3.5 Las fichas del resto de personajes: aspecto y carácter
- ✅ **Separar el aspecto de la personalidad.** Ahora una sola frase mezcla las dos cosas («quién es: aspecto y carácter»), y los personajes que aparecen jugando solo tienen eso y lo que quieren.
- **Ficha de cualquier personaje:**

| Sección | Qué es | Ejemplo |
|---|---|---|
| **Aspecto** | Físico, ropa, un rasgo reconocible | «Alta, pelo canoso recogido, una quemadura en el dorso de la mano» |
| **Carácter** | Cómo es de verdad, cómo habla, una manía | «Paciente y rencorosa; habla poco y en voz baja; cuenta las monedas dos veces» |
| **Aparenta** | Su fachada ante los demás (✅ ya existe en los rostros) | «Una tendera amable y servicial» |
| Quiere, Oculta, Choca contigo, Contigo… | Sin cambios | |

- **Por qué:** coherencia física (nadie cambia de color de ojos a mitad de historia), una voz propia para cada personaje, y la diferencia entre la fachada y el carácter de verdad es lo que el narrador deja escapar en el subtexto. Además, el aspecto serviría para los retratos si algún día llegan las imágenes (ver 10).
- **Quién lo rellena:** los rostros nacen así al crear el mundo; a los que aparecen jugando, el analista les da las dos cosas por separado al crear su ficha. Se pueden editar a mano, como todo.
- **Coste:** al narrador le llegan el aspecto y el carácter de quien está en escena, unos 20-30 tokens por personaje.
- ✅ **Hecho** (rama `retratos`): sección `## Aspecto` en las fichas; la descripción es quién es y su carácter.

---

## 4. Las pruebas: arriesgarse con cartas

- ✅ Hay un **botón para arriesgarse** y **se ve el resultado**.
- ✅ **Con cartas en lugar de dados**, para que todo el azar de Fábula salga del tarot.

### 4.1 Cómo es una prueba
1. **Escribes lo que intentas** y pulsas **«Arriesgar»**, o el árbitro te lo sugiere (ver 4.4).
2. **El árbitro** (una llamada corta a la IA, unos 3 segundos) decide:
   - el **palo de triunfo** según cómo lo intentas: abrirte paso a golpes es Espadas; convencerle con dulzura, Copas;
   - la **dificultad**: fácil, media o difícil. El mundo roba 1, 2 o 3 cartas;
   - si encaja algún **Definidor** o tu **As de tipo A**.
3. **Python reparte:** tú robas tantas cartas como tu aptitud en ese palo, más dos (y más si hay as). El mundo roba las suyas.
4. ✅ **Eliges qué carta juegas**, viendo tu mano en pantalla. El mundo juega la mejor de las suyas.
   - **Dónde va la mano:** sustituye a la caja de escribir mientras dura la prueba (no hace falta escribir y no tapa la narración ni el panel). Una fila de cartas pequeñas con su palo y valor, y al lado la del mundo. Al elegir, el resultado sale en el chat y vuelve la caja. En el móvil, la fila se desliza de lado.
5. **Resultado:**

| Cartas | Resultado |
|---|---|
| La tuya es de triunfo y la del mundo no | **Éxito total:** lo consigues (y puedes contarlo tú, ver 4.3) |
| Ninguna es de triunfo, o las dos lo son, y la tuya es más alta o igual (el As vale 11) | **Éxito con complicación:** lo consigues, pero hay un precio |
| Gana la del mundo | **Fallo:** no lo consigues y algo cambia (ver 4.2) |

6. **Lo que se ve en el chat:** tu carta, la del mundo y el resultado. Al narrador le llega una línea («Fallo. Consecuencia moderada, social: …»).

### 4.2 El fallo siempre cambia algo
Un fallo nunca es «no pasa nada», porque entonces volverías a intentarlo sin más.
- ✅ **Cada fallo deja siempre una consecuencia** (ver 5). Además, el narrador puede añadir otra complicación: te descubren, pierdes algo (quizá por un tiempo), algo fácil se vuelve difícil o una amenaza avanza.
- ✅ **«Conseguirlo a un precio»** también deja una consecuencia, leve. Así elegirlo tiene peso frente a «Retirarme sin daño».

### 4.3 Detalles
- ✅ **Éxito con complicación:** eliges tú con dos botones, «Conseguirlo a un precio» o «Retirarme sin daño».
- ✅ **Éxito total:** una caja opcional «Cuéntalo tú» para narrar cómo lo consigues. Si no escribes nada, lo narra Fábula.
- ⏸️ **Para más adelante** (no hacen falta por ahora; se pueden añadir sin cambiar lo demás):
  - **Percepción:** fallar no hace daño, pero da una pista engañosa (la siguiente prueba con una carta menos). Un éxito total permite **dos preguntas** que el narrador responde con la verdad.
  - **Prepararse:** una acción que no resuelve nada, pero da una carta más en la siguiente prueba relacionada.

### 4.4 ✅ El árbitro
Además del botón «Arriesgar», el árbitro **te avisa** cuando detecta riesgo («Esto tiene riesgo: ¿quieres arriesgarte?»). Puedes aceptar o seguir sin prueba.

---

## 5. Consecuencias y muerte

- ✅ **6 casillas:** 1-2 leves, 3-4 moderadas y 5-6 graves. Pueden ser **físicas, mentales o sociales**.
- ✅ **Duración:** las leves, cinco turnos o hasta el siguiente paso, lo que llegue antes; las moderadas, hasta el final de la aventura; las graves, para siempre.
- ✅ **Gravedad con cartas:** según la diferencia entre la carta del mundo y la tuya: 1-3 (o si la tuya era más alta pero sin triunfo), leve; 4-6, moderada; 7 o más, grave. Si la casilla ya está ocupada, se usa la siguiente.
- ✅ **El tipo**, según la aptitud con que lo intentaste: Vigor → física; Empatía → social; Ingenio o Saber → mental. El narrador decide cuál es en concreto y el analista la anota en pocas palabras («costilla rota»).
- ✅ **Recuperar Influencia:** al recibir una consecuencia (sustituye a «al fallar»).
- ✅ **Se ven** en el chat al recibirlas y al curarse, en el panel y en pequeño junto a tu Influencia.
- ✅ **El narrador las tiene en cuenta**, y una consecuencia puede costarte una carta en las pruebas donde pesa.
- ✅ **Muerte opcional:** una casilla en el formulario, «El protagonista puede morir».
  - **Marcada:** al llenar la sexta, la historia llega a un final dramático (muerte, captura, exilio…) y el narrador cuenta un epílogo. Ahí termina la partida.
  - **Sin marcar:** el personaje sufre, pero no muere. La sexta consecuencia es un golpe grave y la historia sigue.
- En el panel: tus consecuencias en la tarjeta de tu personaje.

---

## 6. El destino durante la partida

| Mecánica | 💡 Cómo funciona |
|---|---|
| **Carta de cada paso** | Se revela al llegar al paso (ver 2). |
| **Momentos de visión** | Como mucho dos por aventura: al despertar la amenaza al acecho y en el clímax. Se revelan 2-3 cartas de Visión como una «visión compartida». Unas marcan lo que va a pasar y otras el estado de ánimo de los presentes. |
| **Tu visión** | Al empezar recibes una carta de Visión como presagio, visible en tu ficha. Un botón «Usar mi visión» hace que el destino te dé un momento favorable relacionado con ella. Si no la usas, puede cumplirse más tarde a su manera. |
| **Preguntar al destino** | Un botón para preguntas de sí o no («¿Me ha seguido alguien?»). Eliges «probable», «a medias» o «improbable», Python saca dos cartas y responde «Sí», «Sí, pero…», «No», «No, y además…». El narrador lo respeta. |
| **Personajes nuevos con carta** | Cuando aparece alguien que merece ficha, una carta de Visión inspira su trasfondo, lo que quiere y su carácter. Su **reacción contigo** fija los sentimientos iniciales: número par, favorable; impar, hostil; el valor marca la intensidad. Se une a los sentimientos de la v0.5. |
| **Cuando la historia se estanca** | Si pasan varios turnos sin avanzar de paso, una carta según su palo: se anuncia un peligro, se revela un detalle, un personaje actúa, una amenaza avanza o pasa algo inesperado. |

---

## 7. Relojes y «el mundo cambia»

- 💡 **Reloj de amenaza:** la amenaza al acecho tiene un reloj de 6 casillas visible en el panel. Avanza con el tiempo (un paso de la aventura sin enfrentarla) y con tus fallos. Al llenarse, estalla: se adelanta el paso «La amenaza despierta».
- ✅ **El clímax como reloj** (hecho en la B3): un reloj de 4 casillas; un éxito total marca 2, «conseguirlo a un precio» 1 (y deja una consecuencia) y un fallo 0.
- ✅ **Tras el clímax, eliges** (salvo que hayas muerto):
  - **«Otra aventura»:** una carta de Visión decide algo que **cambia en el mundo** como consecuencia de la aventura, y se hace una **nueva tirada** para la siguiente: misión, lugares y cartas de los pasos nuevos; las amenazas continúan, evolucionan o se sustituyen según lo que resolvió la aventura, y el secreto sigue mientras no se descubra, en el **mismo mundo y con los mismos personajes** (que recuerdan lo que pasó). Como temporadas de una serie.
  - **«Terminar aquí»:** el narrador cuenta el final de la historia tras el clímax, un epílogo, y la partida se cierra.
  - Las consecuencias moderadas se curan al acabar la aventura; las graves te acompañan a la siguiente.

---

## 8. Cómo se verá

- **Las cartas en el chat**, en el mismo estilo discreto que los pensamientos: nombre, orientación y sentido. Por ejemplo: «La Luna, invertida — un engaño que se disipa».
- **Pruebas:** tu mano de cartas para elegir, la carta del mundo y el resultado.
- **En el panel:**
  - una pestaña **«Tirada»** con todas las cartas de la partida;
  - en la tarjeta de tu personaje: aptitudes, Definidores, Ases, Influencia, Consecuencias y Visión;
  - el reloj de la amenaza.
- 💡 **Ilustraciones clásicas del tarot** (1909, dominio público), en una fase posterior. Al principio, solo texto con el símbolo del palo.

---

## 9. Orden de trabajo propuesto

| Fase | Qué incluye | Estado |
|---|---|---|
| **A. Baraja y adivinación** | Los dos mazos, la adivinación del mundo (sustituye a los ingredientes), la frase resumen, la carta de cada paso, cartas visibles y pestaña «Tirada» | ✅ Hecha (ver `NOTAS_DEV.md`) |
| **B. Ficha y pruebas** | **B1** ✅ aptitudes por palo (Ingenio, Vigor, Empatía, Saber), los tres Definidores y el aspecto (sustituyen a «¿Quién eres?»). **B2** ✅ el botón «Arriesgar» con mano de cartas y el árbitro. **B3** ✅ consecuencias, muerte opcional, clímax con reloj y otra aventura | ✅ Hecha |
| **C. Influencia y Ases** | Influencia (ventaja con un Definidor, añadir un hecho, recuperarla con complicaciones de «Lo que te pesa»; «salvar una prueba» ya está), Ases de tipo A y B | ✅ Decidida, pendiente de hacer |
| **D. El destino responde** | Momentos de visión, tu visión, preguntar al destino, personajes nuevos con carta, cartas cuando la historia se estanca | 💡 |
| **E. Relojes y cambios** | Reloj de amenaza, clímax con reloj, «el mundo cambia» | 💡 |
| **F. Ilustraciones** | Cartas clásicas de 1909 | 💡 |

Cada fase se puede jugar por sí sola, se prueba con Gemma y se publica como versión.

### Otras cosas pendientes (fuera de las mecánicas)
- **Longitud de la narración:** con el mundo rico, el narrador pasa de las 150 palabras.
- **Lazos y tensión entre personajes** (no solo hacia el protagonista).
- **Probar el modelo «Ligero»** (`gemma4:e4b`).

---

## 10. Más adelante: imágenes y modo novela visual

💡 **Idea para el futuro**, fuera del orden de trabajo actual. Es viable y encaja con cómo está hecha Fábula, pero va después de las mecánicas.

### Qué sería
Imágenes de **personajes y lugares** generadas en local, y un **modo novela visual**: el lugar como fondo, el personaje que habla delante y la narración en una caja de texto.

### Cómo encaja con lo que ya hay
- **Un servidor de imágenes aparte, como Ollama**, al que Fábula habla por HTTP. Así el `.exe` no crece (meter el motor de imágenes dentro añadiría unos 3 GB). Candidatos:
  - *sd-server* (stable-diffusion.cpp): ligero, sin Python, el más parecido a Ollama;
  - *ComfyUI*: más potente (expresiones con IP-Adapter, estilos propios), pero más pesado;
  - Ollama, si su generación de imágenes llega bien a Windows (comprobar antes de apostar por ello).
- **Instalación como con Ollama:** Fábula ofrece descargar el servidor y el modelo (varios GB), **pidiendo permiso** y con barra de progreso. Una casilla **«Con imágenes»**, desactivada por defecto.
- **El analista ya devuelve quién está en escena y dónde.** Solo habría que añadir la **emoción** de cada personaje y **quién habla**, con muy pocos tokens. El narrador no tiene que hacer nada nuevo.

### Coherencia: que cada personaje tenga siempre la misma cara
- **Cada personaje y cada lugar se genera una sola vez**, al aparecer por primera vez, y la imagen se guarda en la carpeta de la partida (`imagenes/`), junto a las fichas.
- **El prompt de la imagen lo construye Python** a partir de la ficha (descripción, aspecto, fachada), con una **semilla fija** y un **estilo fijo por partida** elegido según el tipo de historia (por ejemplo, grabado antiguo para fantasía oscura, tinta y acuarela para un cuento). No lo improvisa la IA de texto.
- **Expresiones** (neutral, enfadada, triste, asustada…): 3-4 por personaje, a partir de su imagen base. Necesita IP-Adapter o similar, lo que probablemente obliga a usar ComfyUI.

### Lo que hay que tener en cuenta
- **Memoria de la tarjeta gráfica.** El modelo de texto y el de imagen compiten por ella. Con 12 GB, Gemma 4 12B (unos 8-9 GB) y SDXL-Turbo **no caben a la vez**: habría que descargar Gemma para pintar (`keep_alive: 0`) y volver a cargarla, unos 5-10 s cada vez. Para reducirlo:
  - **generar en tandas**: todos los rostros y lugares de golpe al crear el mundo, y los personajes nuevos al final del turno;
  - o un modelo de imagen más ligero que quepa junto a Gemma, con menos calidad.
  - Sin tarjeta gráfica, cada imagen tarda minutos: la opción debería ofrecerse solo si hay tarjeta suficiente (Fábula ya mide su memoria con `gpu_memory_gb()`).
- **Licencias de los modelos de imagen:** FLUX.1-schnell es libre (Apache 2.0). SD 1.5 y SDXL usan licencias OpenRAIL, que permiten redistribuirlos pero arrastran restricciones de uso. FLUX.1-dev es solo para uso no comercial. Revisarlas antes de elegir.
- **Contenido sensible:** con dark romance o terror, el modelo puede generar imágenes explícitas o desagradables. Hacen falta indicaciones negativas fijas, que el campo **«Evitar»** se aplique también a las imágenes, y el filtro de seguridad del modelo activado.

### Fases
| Fase | Qué incluye |
|---|---|
| **I1. Ilustraciones del tarot** | Las cartas clásicas de 1909 (dominio público). No necesita IA: es la fase F de las mecánicas. |
| **I2. Retratos y fondos** | Una imagen por personaje y por lugar, generada una vez y guardada; se ven en el panel de Fichas. Con esto ya se consigue la mayor parte del efecto. **🔨 Retratos hechos en beta** (rama `retratos`): sd-server + Z-Image Turbo, estilo de carta de tarot; falta la descarga automática y los fondos. |
| **I3. Modo novela visual** | Fondo del lugar, el personaje que habla delante y la narración en una caja. Es casi todo CSS, más la emoción y quién habla del analista. |
| **I4. Expresiones y acabado** | Expresiones por personaje, quitar el fondo de los retratos (*rembg*) y, quizá, un estilo propio entrenado. |

❓ **Por decidir cuando llegue el momento:** qué servidor y qué modelo (pensando en la licencia y en los 12 GB), y si las imágenes se generan en tandas o al momento.

---

## 11. Preguntas abiertas (resumen)

1. ~~¿**Cartas en lugar de dados**?~~ ✅ Sí, cartas.
2. ~~¿**Eliges tú** qué carta juegas?~~ ✅ Sí; la mano sustituye a la caja de escribir durante la prueba.
3. ~~¿**4 palos** o **6 aptitudes**?~~ ✅ 4 palos con nombres según la historia, que puedes cambiar al crear el mundo.
4. ~~¿**Ases**?~~ ✅ Los dos desde el principio.
5. ~~**Éxito con complicación**~~ ✅ Eliges tú con dos botones.
6. ~~**Éxito total**~~ ✅ Con «Cuéntalo tú» opcional.
7. ~~**El árbitro**~~ ✅ Te avisa cuando hay riesgo.
10. ~~**Percepción** y **Prepararse**~~ ⏸️ Para más adelante, fuera de la fase B.
8. ~~¿**Carta aclaratoria**?~~ ❌ Descartada: basta con «Otro mundo».
9. ~~¿Empezamos por la **fase A**?~~ ✅ Hecha.

---

## 12. Para más adelante: mejoras de la revisión del sistema (diciembre de 2026)

Salen de una revisión del sistema de cartas con una simulación de 100.000 pruebas. Valen para las dos versiones: Fábula y **Fábula de mesa**, el reglamento en papel para jugar en solitario con una baraja de tarot física (publicado como artifact en claude.ai, «Fábula de mesa», con un PDF en A4 para imprimir). Quedan apuntadas para hacerlas más adelante.

### Lo que dijo la simulación
- En una prueba media, con 0 puntos en la aptitud se consigue el 52 % de las veces (26 % éxito total); con 3 puntos, el 72 % (45 % éxito total). La progresión es razonable.
- El oráculo en papel (una carta, el As vale 11) da «sí» el 80 % con umbral 4, el 60 % con umbral 6 y el 40 % con umbral 8. **«A medias» no está a medias.**
- **Elegir carta no es una decisión real:** con la mano delante siempre hay una jugada claramente mejor, y las cartas que no juegas se descartan. Es «roba varias y quédate la mejor» disfrazado. Es el punto más débil del sistema.
- En papel no hay nada que meta presión si no fallas: la amenaza no avanza sola.

### Los cambios
1. **Mano que se conserva.** Al empezar la aventura robas cinco cartas de Números; después de cada prueba repones solo una (o las que diga la aptitud). Jugar tu mejor carta ahora tiene un coste para después, y elegir pasa a ser una decisión.
   - Fábula: la mano se ve siempre en el panel, no solo durante la prueba. Hay que repensar cómo encajan la aptitud, los Ases en la manga y las consecuencias que quitan una carta (quizá la aptitud marca el tamaño máximo de la mano o cuántas repones).
   - Papel: cambiar el apartado de pruebas y volver a calcular las probabilidades que da el reglamento.
2. **Reloj de la sombra.** Cada fallo, y cada escena que se cierra sin avanzar en la misión, añade una carta de Visiones boca arriba junto a la tirada. Con cinco, lo que acecha llega aunque no toque. Su palo puede inspirar cómo se acerca.
   - Fábula: es el «Reloj de amenaza» del apartado 7, que sigue sin hacer; se puede hacer con cartas en lugar de casillas.
   - Papel: es nuevo; añadirlo a «Cómo se juega» y a la ficha del mundo.
3. **Oráculo «a medias» con umbral 7**, para que sea un 50 % exacto.
   - Fábula: revisar las probabilidades de «Preguntar al destino» (usa dos cartas) para que «a medias» también sea la mitad.
   - Papel: cambiar la tabla del oráculo (sí con 7 o más; «sí, pero» con justo 7; «no, pero» con justo 6).

### Valoración de entonces, para comparar después
Sobre 10. Fábula: originalidad 6, planteamiento 7,5, atractivo 6,5, presentación 7,5. Fábula de mesa: originalidad 5, planteamiento 7, atractivo 7,5, presentación 8. Lo más propio de las dos es la tirada de nueve cartas que se destapa al jugar; en la digital, además, que las reglas las resuelva el código y que los personajes disimulen lo que sienten. Con la mano que se conserva, el planteamiento subiría a un 8,5.

---

## 13. Hecho: la ficha del mundo (cómo se crean el mundo, sus lugares y lo fantástico)

Sale de las primeras pruebas con amigas (diciembre de 2026): el terror se llenaba de monstruos aunque se eligiera «sin fantasía», y la fantasía «contenida» se desbordaba con los turnos. Al revisarlo se ve que el problema es más general: el mundo tiene poca estructura, sea fantástico o no.

### Lo que falla ahora
- **La fantasía se decide en cinco sitios que se pisan:** la ambientación, el nivel de «Elementos fantásticos», la plantilla de la trama («lo que acecha»), la escala del tono («lo sobrenatural», «brujas, hadas») y las cartas. Varios dicen «por encima de todo».
- **Combinaciones contradictorias:** «Ambientación: Fantasía» con «contenida» pide un mundo de fantasía con un solo elemento fantástico; con tono oscuro y cuento, la escala pide además brujas y maldiciones.
- **Se dice cuánta fantasía, no cómo es:** nadie pregunta qué es, quién lo sabe, qué puede y qué no, cuánto cuesta ni cómo se nota en el día a día.
- **El mundo no guarda sus reglas.** El narrador recibe la situación, las amenazas y el secreto, pero no cómo funciona el mundo: ni lo fantástico, ni quién manda, ni qué está prohibido. Lo reinventa cada turno.
- **Los lugares son un nombre, una descripción y un objetivo:** sin tipo propio de la ambientación, sin quién los frecuenta, sin reglas ni variedad.
- **Todo va en una llamada enorme** (más de 20 campos): lo importante del marco se pierde entre los rostros, las aptitudes y los nombres libres.

### Lo que se va a hacer
1. **Separar dos preguntas.**
   - *¿Dónde?* Nuestro mundo (hoy, el pasado, un pueblo) o uno inventado. Lo decide la ambientación (ya decide nombres reales o inventados: `world.realistic`).
   - *¿Cuánto de lo imposible?* Niveles concretos:
     - **Ninguna:** todo tiene explicación; el miedo y lo extraño son humanos.
     - **Contenida:** el mundo es normal, pero hay *una* cosa imposible, secreta o en la que casi nadie cree.
     - **Equilibrada:** lo fantástico es conocido y forma parte de la vida, con límites claros.
     - **Desbordante:** un mundo extraño donde casi todo es posible, pero coherente.
   - La página dice en una línea qué significa la combinación elegida.
2. **La ficha del mundo, para todas las historias** (no solo las fantásticas). La genera la IA, se guarda en `historia.md` y le llega al narrador en cada turno, como el secreto:
   - **Cómo funciona:** quién manda de verdad y cómo; las normas que todos siguen (escritas o no); qué está prohibido o mal visto y qué pasa si lo haces; de qué vive la gente; qué tecnología o medios hay.
   - **Capas de verdad:** lo que todos saben, lo que se rumorea y lo que de verdad pasa (el secreto actual pasa a ser la última capa). Sirve igual para una conspiración en un ministerio, una familia con secretos o una magia oculta.
   - **Lo fantástico** (solo si el nivel no es «ninguna»): qué es (uno en «contenida», hasta tres en las demás), quién lo sabe, qué puede y qué no, su precio, cómo se nota en el día a día y qué tiene que ver con las amenazas.
3. **Lugares con forma.** Cada uno, además de nombre y objetivo:
   - un tipo propio de la ambientación (en una ciudad de hoy: un bar, un portal, el metro);
   - quién lo controla o lo frecuenta;
   - sus reglas: quién puede entrar, qué no se puede hacer allí;
   - un detalle concreto que lo haga memorable;
   - su relación con lo fantástico o con el secreto, solo si la tiene.
   - Regla de variedad: no todos interiores, no todos ruinas.
4. **Un orden de prioridad único, escrito una vez:** lo que pide el jugador y lo que hay que evitar → dónde y cuánto de lo imposible → tono y escala → trama → cartas (solo inspiran). Fuera los «por encima de todo» sueltos; las plantillas de trama y las escalas, en neutro («lo que acecha» puede ser una persona o una criatura, según la fantasía).
5. **Dos llamadas para crear el mundo** (por decidir: siempre, solo con IA de internet, o nada): primero el marco (lugar, época, ficha del mundo) y después, sobre él, los rostros, la misión y los lugares. Más coherente, pero más lento con la IA local.

### Orden
Primero la ficha del mundo (2), que es lo que más cambia las partidas; después los lugares (3) y el orden de prioridad (4); los niveles en la página (1) y las dos llamadas (5), al final.

### Cómo quedó (diciembre de 2026)
Todo hecho, con las dos llamadas siempre, una detrás de otra. Además:
- **Semillas de conflicto** (`tarot.SEEDS`): 18 situaciones concretas por palo. Python sortea tres para la carta de la situación y de cada amenaza (los arcanos mayores, de todos los palos) y van junto a su campo. Comercio, escasez y deudas solo salen si los trae una semilla de Oros.
- **Interés romántico:** «al azar» (alguien nuevo unas 7 de cada 10 veces), «alguien nuevo» o «uno de los rostros».
