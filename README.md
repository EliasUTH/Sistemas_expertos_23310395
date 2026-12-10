# Analizador Lógico y Motor de Inferencia con Interfaz de Voz

Aplicación de escritorio desarrollada en **Python** y **Tkinter** que permite traducir lenguaje natural a **lógica proposicional**, gestionar una base de conocimiento persistente, ejecutar inferencias mediante **encadenamiento hacia adelante y hacia atrás**, visualizar **árboles sintácticos** e interactuar de forma bidireccional mediante **reconocimiento y síntesis de voz**.

## Tabla de Contenidos

* [Características Principales](#características-principales)
* [Requisitos e Instalación](#requisitos-e-instalación)
* [Ejecución](#ejecución)
* [Guía de Uso de la Interfaz](#guía-de-uso-de-la-interfaz)
  * [1. Barra Superior y Control de Voz](#1-barra-superior-y-control-de-voz)
  * [2. Entrada de Reglas y Hechos](#2-entrada-de-reglas-y-hechos)
  * [3. Barra de Herramientas Principal](#3-barra-de-herramientas-principal)
  * [4. Pestañas de Trabajo](#4-pestañas-de-trabajo)
* [Sintaxis y Conectivos Lógicos Soportados](#sintaxis-y-conectivos-lógicos-soportados)
* [Comandos de Voz Disponibles](#comandos-de-voz-disponibles)
* [Persistencia de Datos](#persistencia-de-datos)

## Características Principales

* **Analizador Sintáctico Recursivo:** Traduce oraciones en español a fórmulas proposicionales respetando la precedencia de operadores (`NO > Y > O > SII`).
* **Base de Conocimiento Automática:** Extrae proposiciones simples (átomos) asignándoles letras (`p`, `q`, `r`, ...) y evita reglas duplicadas.
* **Motor de Inferencia Proposicional:**
  * **Encadenamiento hacia adelante (*Forward Chaining*):** Deduce todos los hechos posibles aplicando *Modus Ponens*, *Modus Tollens*, *Silogismo Disyuntivo*, *Equivalencia* y *Negación de Conjunción*, detectando además posibles contradicciones.
  * **Encadenamiento hacia atrás (*Backward Chaining*):** Verifica si una meta específica puede demostrarse y construye el árbol de submetas y reglas que la justifican.
* **Visualizador de Árbol Sintáctico:** Genera una representación gráfica en ventana emergente de la estructura lógica (AST) de cualquier regla almacenada.
* **Interfaz de Voz Bidireccional (STT + TTS):** Permite dictar reglas, formular metas por micrófono, usar comandos naturales y escuchar las respuestas del sistema en voz alta.

## Requisitos e Instalación

El programa requiere **Python 3.8 o superior**. Las librerías gráficas (`tkinter`) y de manejo de datos vienen incluidas en Python, pero para habilitar las funciones de micrófono y voz es necesario instalar las dependencias de audio:

```bash
pip install SpeechRecognition sounddevice pyttsx3
```

> **Nota para usuarios de Windows:** Si deseas utilizar el motor nativo de voz de Windows (SAPI5) para evitar latencias en la lectura en voz alta, instala también:
>
> ```bash
> pip install pywin32
> ```

*(Si no se instalan las librerías de audio, la aplicación seguirá funcionando con normalidad en modo texto).*

## Ejecución

Ubícate en la carpeta del proyecto y ejecuta el archivo principal:

```bash
python 1.8.py
```

## Guía de Uso de la Interfaz

La ventana principal está dividida en cuatro zonas principales para facilitar el flujo de trabajo:

### 1. Barra Superior y Control de Voz

Ubicada en la parte superior derecha del encabezado verde:

* **Casilla `🔊 Voz activa`:** Activa o desactiva las respuestas habladas del sistema en cualquier momento.
* **Botón `⏹ Silenciar`:** Detiene inmediatamente la locución actual si el sistema está leyendo un resultado largo.
* **Indicador de estado:** Muestra en tiempo real qué está haciendo el módulo de audio (`Voz lista`, `🎙 Calibrando ruido ambiente...`, `🎙 Escuchando... habla ahora`, `⏳ Transcribiendo voz...`, `🔊 Hablando...` o `Voz silenciada`).

### 2. Entrada de Reglas y Hechos

* **Cuadro de texto superior:** Permite escribir una o varias reglas condicionales o hechos simples (**uno por cada línea**).
* Al iniciar, incluye un ejemplo precargado (`Si es de día, entonces voy a trabajar.`, etc.) listo para probar.

### 3. Barra de Herramientas Principal

Debajo del cuadro de texto encontrarás los siguientes botones de acción:

| Botón | Función |
| :--- | :--- |
| **`Agregar a Base`** | Analiza todas las líneas escritas en el cuadro de texto, extrae los átomos nuevos, registra las fórmulas en la base de conocimiento y guarda los cambios automáticamente. |
| **`🎙 Dictar Regla / Hecho`** | Activa el micrófono para dictar una regla o hecho en voz alta. Al terminar de hablar, lo transcribe, lo agrega a la base y lo confirma por voz. |
| **`🎙 Asistente de Voz`** | Modo manos libres inteligente. Interpreta automáticamente si quieres agregar una regla, ejecutar una inferencia hacia adelante o demostrar una meta según lo que digas. |
| **`Ver Árbol (Regla)`** | Abre una ventana gráfica mostrando el árbol sintáctico (operadores y átomos) de la regla que tengas seleccionada en la pestaña *Base de Conocimiento*. |
| **`Encad. Adelante`** | Cambia a la pestaña de encadenamiento hacia adelante y ejecuta automáticamente la deducción completa. |
| **`Encad. Atrás`** | Cambia a la pestaña de encadenamiento hacia atrás y enfoca el campo de consulta de metas. |
| **`Ayuda`** | Muestra una ventana emergente con un resumen rápido de los conectivos soportados y funciones disponibles. |
| **`Borrar todo`** | Elimina todos los átomos y reglas almacenados en la base de conocimiento (previa confirmación). |

### 4. Pestañas de Trabajo

1. **`Átomos (Diccionario)`:**
   * Muestra la tabla con cada proposición simple identificada y la letra proposicional asignada (`p`, `q`, `r`...).
   * Al hacer clic sobre una fila, el sistema lee en voz alta el átomo seleccionado.

2. **`Base de Conocimiento`:**
   * Lista todas las reglas y hechos registrados con su identificador (`R1`, `R2`...), su texto original en lenguaje natural y su traducción a fórmula lógica simbólica.
   * Seleccionar una fila permite leerla en voz alta o inspeccionar su estructura con el botón **`Ver Árbol (Regla)`**.

3. **`Encadenamiento Adelante`:**
   * Al pulsar **`Ejecutar Encadenamiento Adelante`**, el motor analiza los hechos conocidos y muestra en pantalla (y narra por voz):
     1. **Hechos iniciales** detectados.
     2. **Orden de disparo de reglas** paso a paso y qué regla lógica se aplicó.
     3. **Nuevas conclusiones deducidas**.
     4. **Estado final** de todas las proposiciones conocidas y alertas en caso de **contradicciones**.

4. **`Encadenamiento Atrás`:**
   * **Campo `Meta a demostrar`:** Permite escribir una pregunta/proposición (ej. `¿voy a trabajar?` o `no gano dinero`) o elegir una sugerencia generada automáticamente a partir de los átomos existentes.
   * **Botón `Demostrar Meta`** (o tecla `Enter`): Evalúa si la meta es demostrable y despliega en pantalla el **árbol de reglas y submetas** (`[✓]` demostrada / `[✗]` no demostrada).
   * **Botón `🎙 Preguntar Meta`:** Permite dictar la pregunta directamente por micrófono para demostrarla al instante.

## Sintaxis y Conectivos Lógicos Soportados

El analizador normaliza acentos, mayúsculas y signos de puntuación automáticamente. Puedes utilizar las siguientes estructuras:

| Operación Lógica | Palabras clave en español | Símbolo generado | Ejemplo |
| :--- | :--- | :---: | :--- |
| **Negación** | `no` | `¬` | `No llueve` |
| **Conjunción** | `y`, `pero` | `∧` | `Estudio y trabajo` |
| **Disyunción** | `o` | `∨` | `Llueve o hace sol` |
| **Condicional** | `Si ..., entonces ...` / `Si ..., ...` | `→` | `Si es de día, entonces voy a trabajar.` |
| **Bicondicional** | `si y solo si` | `↔` | `Apruebo si y solo si estudio` |
| **Agrupación** | `( ... )` | `( )` | `Si (A o B) y no C, entonces D.` |

## Comandos de Voz Disponibles

Al utilizar el botón **`🎙 Asistente de Voz`**, puedes emplear frases naturales como:

* **Para ejecutar encadenamiento hacia adelante:**
  * *"Deduce todo"*
  * *"Encadenamiento hacia adelante"*
  * *"¿Qué puedes concluir?"*
  * *"Analiza los hechos"*

* **Para consultar una meta (encadenamiento hacia atrás):**
  * *"Pregunta si voy a trabajar"*
  * *"Demuestra que gano dinero"*
  * *"¿Es verdad que hace sol?"*
  * *"Verifica si no llueve"*

* **Para agregar conocimiento:**
  * Cualquier otra frase o regla será registrada directamente en la base (puedes decir *"abre paréntesis"* y *"cierra paréntesis"* para dictar expresiones agrupadas).

## Persistencia de Datos

Toda la información ingresada se guarda de forma automática y atómica en un archivo llamado **`conocimiento_logico.json`** ubicado en el mismo directorio que `1.8.py`. Al volver a abrir la aplicación, tus átomos y reglas se cargarán automáticamente.
