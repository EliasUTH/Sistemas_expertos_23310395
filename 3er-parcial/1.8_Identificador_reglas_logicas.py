import array
from collections import deque
import json
import math
import os
import queue
import re
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

try:
    import speech_recognition as sr
except ImportError:
    sr = None

try:
    import sounddevice as sd
except ImportError:
    sd = None

try:
    import pyttsx3
except ImportError:
    pyttsx3 = None

try:
    import win32com.client as win32_client
    import pythoncom
except ImportError:
    win32_client = None
    pythoncom = None

ARCHIVO = Path(__file__).resolve().with_name('conocimiento_logico.json')


def normalizar(texto):
    t = unicodedata.normalize('NFD', texto.casefold())
    t = ''.join(c for c in t if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', t).strip(' .,!¡¿?;:')


def _a_tupla(obj):
    if isinstance(obj, list):
        return tuple(_a_tupla(x) for x in obj)
    return obj


class AnalizadorRecursivo:
    """Analizador por descenso recursivo adaptado para soportar negación y equivalencia.
    Precedencia: NO > Y > O > SII.
    """
    def __init__(self, texto):
        texto = re.sub(r'\bsi\s+y\s+solo\s+si\b', '↔', texto, flags=re.I)
        self.tokens = re.findall(r'\(|\)|\b(?:y|o|pero|no)\b|↔|[^()\s]+', texto, flags=re.I)
        self.pos = 0

    def actual(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def operador(self):
        t = self.actual()
        if not t:
            return None
        if t == '↔':
            return '↔'
        n = normalizar(t)
        return n if n in ('y', 'o', 'pero', 'no') else None

    def leer(self):
        if not self.tokens:
            raise ValueError('No hay afirmaciones para analizar.')
        nodo = self.equivalencia()
        if self.actual() is not None:
            raise ValueError(f'Elemento inesperado: {self.actual()}')
        return nodo

    def equivalencia(self):
        nodo = self.disyuncion()
        while self.operador() == '↔':
            self.pos += 1
            nodo = ('↔', nodo, self.disyuncion())
        return nodo

    def disyuncion(self):
        nodo = self.conjuncion()
        while self.operador() == 'o':
            self.pos += 1
            nodo = ('∨', nodo, self.conjuncion())
        return nodo

    def conjuncion(self):
        nodo = self.termino()
        while self.operador() in ('y', 'pero'):
            self.pos += 1
            nodo = ('∧', nodo, self.termino())
        return nodo

    def termino(self):
        op = self.operador()
        if op == 'no':
            self.pos += 1
            return ('¬', self.termino())

        if self.actual() == '(':
            self.pos += 1
            nodo = self.equivalencia()
            if self.actual() != ')':
                raise ValueError('Falta cerrar un paréntesis.')
            self.pos += 1
            return nodo

        palabras = []
        while self.actual() is not None and self.actual() not in ('(', ')') and not self.operador():
            palabras.append(self.actual())
            self.pos += 1

        afirmacion = ' '.join(palabras).strip(' .,!¡¿?;:')

        if normalizar(afirmacion).startswith('no '):
            afirmacion_limpia = afirmacion[3:].strip()
            return ('¬', ('atomo', afirmacion_limpia))

        if not afirmacion:
            raise ValueError('Hay una afirmación incompleta junto a un conector.')
        if self.actual() == '(':
            raise ValueError('Falta un conector antes del paréntesis.')

        return ('atomo', afirmacion)


def representar(nodo, registrar):
    if nodo[0] == 'atomo':
        return registrar(nodo[1])
    if nodo[0] == '¬':
        return f'¬{representar(nodo[1], registrar)}'
    _, izq, der = nodo
    return f'({representar(izq, registrar)} {nodo[0]} {representar(der, registrar)})'


class BaseConocimiento:
    def __init__(self, archivo=ARCHIVO):
        self.archivo = Path(archivo)
        self.atomos = []
        self.reglas = []
        self.cargar()

    def cargar(self):
        if not self.archivo.exists():
            return
        try:
            datos = json.loads(self.archivo.read_text(encoding='utf-8'))
            self.atomos = datos.get('atomos', [])
            self.reglas = datos.get('reglas', [])
            for r in self.reglas:
                if 'ast' in r:
                    r['ast'] = _a_tupla(r['ast'])
        except (OSError, ValueError, KeyError, TypeError):
            self.atomos, self.reglas = [], []

    def guardar(self):
        self.archivo.parent.mkdir(parents=True, exist_ok=True)
        temporal = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=self.archivo.parent,
                                             prefix='.logica_', suffix='.tmp', delete=False) as fh:
                temporal = Path(fh.name)
                json.dump({'atomos': self.atomos, 'reglas': self.reglas}, fh,
                          ensure_ascii=False, indent=2)
            os.replace(temporal, self.archivo)
        finally:
            if temporal is not None and temporal.exists():
                temporal.unlink()

    def registrar(self, texto):
        clave = normalizar(texto)
        for a in self.atomos:
            if normalizar(a['texto']) == clave:
                return a['id']
        letras = "pqrstuvwxyzabcdefghijklmno"
        indice = len(self.atomos)
        identificador = letras[indice % 26] if indice < 26 else f'{letras[indice % 26]}{indice // 26}'
        self.atomos.append({'id': identificador, 'texto': texto})
        return identificador

    def buscar_id(self, texto):
        """Busca el ID de un átomo sin registrarlo (por texto normalizado o por su letra/ID)."""
        clave = normalizar(texto)
        for a in self.atomos:
            if normalizar(a['texto']) == clave:
                return a['id']
        for a in self.atomos:
            if normalizar(a['id']) == clave:
                return a['id']
        return None

    def texto_de(self, atom_id):
        for a in self.atomos:
            if a['id'] == atom_id:
                return a['texto']
        return atom_id

    def agregar(self, texto):
        texto = texto.strip()
        if not texto:
            return None

        partes = re.match(
            r'^si\s+(.+?)(?:\s*,\s*entonces\s+|\s+entonces\s+|\s*,\s*)(.+?)\s*[.!?]?$',
            texto, flags=re.I | re.S
        )

        if partes:
            ant, cons = (s.strip(' .,!¡¿?;:') for s in partes.groups())
            izquierda = AnalizadorRecursivo(ant).leer()
            derecha = AnalizadorRecursivo(cons).leer()
            ast = ('→', izquierda, derecha)
        else:
            texto_limpio = texto.strip(' .,!¡¿?;:')
            ast = AnalizadorRecursivo(texto_limpio).leer()

        antes = len(self.atomos)
        expresion = representar(ast, self.registrar)

        # Validar si la regla (por su estructura lógica) ya existe para evitar duplicados
        for r in self.reglas:
            if r['expresion'] == expresion:
                del self.atomos[antes:]
                return r

        regla = {'id': f'R{len(self.reglas)+1}', 'texto': texto, 'expresion': expresion, 'ast': ast}
        self.reglas.append(regla)

        try:
            self.guardar()
        except OSError:
            self.reglas.pop()
            del self.atomos[antes:]
            raise
        return regla

    def borrar_todo(self):
        self.atomos, self.reglas = [], []
        self.guardar()


class MotorInferencia:
    """Motor de inferencia proposicional con encadenamiento hacia adelante y hacia atrás."""

    def __init__(self, base: BaseConocimiento):
        self.base = base

    def _id_atomo(self, texto):
        aid = self.base.buscar_id(texto)
        if aid is None:
            raise ValueError(f'La proposición "{texto}" no existe en la base de conocimiento.')
        return aid

    def _formula(self, nodo):
        return representar(nodo, lambda t: self.base.buscar_id(t) or t)

    def _etiqueta_literal(self, atom_id, valor):
        txt = self.base.texto_de(atom_id)
        if valor:
            return f'{atom_id} = V ("{txt}")'
        return f'{atom_id} = F (no "{txt}")'

    def _etiqueta_hablada(self, atom_id, valor):
        txt = self.base.texto_de(atom_id)
        if valor:
            return f'"{txt}" es verdadero'
        return f'"{txt}" es falso'

    def _recolectar_atomos(self, nodo):
        if nodo[0] == 'atomo':
            aid = self.base.buscar_id(nodo[1])
            return [aid] if aid else []
        if nodo[0] == '¬':
            return self._recolectar_atomos(nodo[1])
        izq = self._recolectar_atomos(nodo[1])
        der = self._recolectar_atomos(nodo[2])
        vistos, orden = set(), []
        for a in izq + der:
            if a not in vistos:
                vistos.add(a)
                orden.append(a)
        return orden

    def _evaluar(self, nodo, hechos):
        """Evalúa un AST bajo asignación parcial (True, False o None)."""
        op = nodo[0]
        if op == 'atomo':
            aid = self.base.buscar_id(nodo[1])
            return hechos.get(aid, None)
        if op == '¬':
            v = self._evaluar(nodo[1], hechos)
            return None if v is None else (not v)
        va = self._evaluar(nodo[1], hechos)
        vb = self._evaluar(nodo[2], hechos)
        if op == '∧':
            if va is True and vb is True:
                return True
            if va is False or vb is False:
                return False
            return None
        if op == '∨':
            if va is True or vb is True:
                return True
            if va is False and vb is False:
                return False
            return None
        if op == '→':
            if va is False or vb is True:
                return True
            if va is True and vb is False:
                return False
            return None
        if op == '↔':
            if va is None or vb is None:
                return None
            return va == vb
        return None

    def _extraer_conclusiones(self, nodo, valor_esperado):
        """Extrae pares (atom_id, bool) que quedan forzados cuando `nodo` tiene `valor_esperado`."""
        op = nodo[0]
        if op == 'atomo':
            aid = self.base.buscar_id(nodo[1])
            return [(aid, valor_esperado)] if aid else []
        if op == '¬':
            return self._extraer_conclusiones(nodo[1], not valor_esperado)
        if op == '∧' and valor_esperado is True:
            return (self._extraer_conclusiones(nodo[1], True) +
                    self._extraer_conclusiones(nodo[2], True))
        if op == '∨' and valor_esperado is False:
            return (self._extraer_conclusiones(nodo[1], False) +
                    self._extraer_conclusiones(nodo[2], False))
        if op == '→' and valor_esperado is False:
            return (self._extraer_conclusiones(nodo[1], True) +
                    self._extraer_conclusiones(nodo[2], False))
        return []

    def _describir_condicion(self, nodo, valor, hechos):
        formula = self._formula(nodo)
        v_str = 'V' if valor else 'F'
        if nodo[0] == 'atomo':
            return f'{formula} es {v_str}'
        atomos = self._recolectar_atomos(nodo)
        detalles = [f"{a} = {'V' if hechos[a] else 'F'}" for a in atomos if a in hechos]
        if detalles:
            return f'{formula} es {v_str} ({", ".join(detalles)})'
        return f'{formula} es {v_str}'

    def _describir_condicion_hablada(self, nodo, valor, hechos):
        if nodo[0] == 'atomo':
            aid = self.base.buscar_id(nodo[1])
            if aid:
                return self._etiqueta_hablada(aid, valor)
        atomos = self._recolectar_atomos(nodo)
        detalles = [self._etiqueta_hablada(a, hechos[a]) for a in atomos if a in hechos]
        if detalles:
            return ' y '.join(detalles)
        return f'la condición es {"verdadera" if valor else "falsa"}'

    def _extraer_hechos_iniciales(self):
        hechos = {}
        origenes = {}
        contradicciones = []
        reglas_inferencia = []

        for r in self.base.reglas:
            ast = r['ast']
            conclusiones = self._extraer_conclusiones(ast, True)
            if conclusiones and ast[0] not in ('→', '↔'):
                for aid, val in conclusiones:
                    if aid not in hechos:
                        hechos[aid] = val
                        origenes[aid] = r
                    elif hechos[aid] != val:
                        contradicciones.append(
                            f'Contradicción en hechos iniciales ({r["id"]}): '
                            f'se afirma {self._etiqueta_literal(aid, val)}, '
                            f'pero {origenes[aid]["id"]} ya afirma {self._etiqueta_literal(aid, hechos[aid])}.'
                        )
            else:
                reglas_inferencia.append(r)

        return hechos, origenes, reglas_inferencia, contradicciones

    # ------------------------------------------------------------------
    # 1. ENCADENAMIENTO HACIA ADELANTE (Forward Chaining)
    # ------------------------------------------------------------------
    def encadenamiento_adelante(self):
        hechos, origenes, reglas_inf, contradicciones = self._extraer_hechos_iniciales()
        hechos_iniciales = dict(hechos)
        traza = []
        contradicciones_vistas = set()

        def intentar_aplicar(regla, motivo, motivo_hablado, conclusiones, etiqueta_tipo=''):
            nuevos = []
            for aid, val in conclusiones:
                if aid not in hechos:
                    hechos[aid] = val
                    nuevos.append((aid, val))
                elif hechos[aid] != val:
                    clave_c = (regla['id'], aid, val)
                    if clave_c not in contradicciones_vistas:
                        contradicciones_vistas.add(clave_c)
                        contradicciones.append(
                            f'{regla["id"]}{etiqueta_tipo} entra en contradicción: '
                            f'porque {motivo} → concluye {self._etiqueta_literal(aid, val)}, '
                            f'pero ya se conocía {self._etiqueta_literal(aid, hechos[aid])}.'
                        )
            if nuevos:
                concl_txt = ', '.join(self._etiqueta_literal(a, v) for a, v in nuevos)
                concl_voz = ' y '.join(self._etiqueta_hablada(a, v) for a, v in nuevos)
                paso_num = len(traza) + 1
                num_regla = regla['id'].replace('R', 'la regla ')
                traza.append({
                    'paso': paso_num,
                    'regla': regla['id'],
                    'expresion': regla['expresion'],
                    'tipo': etiqueta_tipo.strip(' ()') or 'Modus Ponens',
                    'descripcion': f'Paso {paso_num}: {regla["id"]}{etiqueta_tipo} se dispara porque {motivo} → {concl_txt}',
                    'voz': f'Paso {paso_num}: {num_regla} se dispara porque {motivo_hablado}, por lo tanto {concl_voz}.',
                    'conclusiones': nuevos,
                })
                return True
            return False

        hubo_cambios = True
        while hubo_cambios:
            hubo_cambios = False

            # Prioridad 1: Modus Ponens (→) y Bicondicional directo (↔)
            for r in reglas_inf:
                ast = r['ast']
                op = ast[0]
                if op == '→':
                    ant, cons = ast[1], ast[2]
                    if self._evaluar(ant, hechos) is True:
                        concl = self._extraer_conclusiones(cons, True)
                        motivo = self._describir_condicion(ant, True, hechos)
                        motivo_voz = self._describir_condicion_hablada(ant, True, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl):
                            hubo_cambios = True
                elif op == '↔':
                    izq, der = ast[1], ast[2]
                    vi = self._evaluar(izq, hechos)
                    vd = self._evaluar(der, hechos)
                    if vi is not None:
                        concl = self._extraer_conclusiones(der, vi)
                        motivo = self._describir_condicion(izq, vi, hechos)
                        motivo_voz = self._describir_condicion_hablada(izq, vi, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (↔)'):
                            hubo_cambios = True
                    if vd is not None:
                        concl = self._extraer_conclusiones(izq, vd)
                        motivo = self._describir_condicion(der, vd, hechos)
                        motivo_voz = self._describir_condicion_hablada(der, vd, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (↔)'):
                            hubo_cambios = True

            if hubo_cambios:
                continue

            # Prioridad 2: Modus Tollens (→) y Silogismo Disyuntivo (∨ / ¬∧)
            for r in reglas_inf:
                ast = r['ast']
                op = ast[0]
                if op == '→':
                    ant, cons = ast[1], ast[2]
                    if self._evaluar(cons, hechos) is False:
                        concl = self._extraer_conclusiones(ant, False)
                        motivo = self._describir_condicion(cons, False, hechos)
                        motivo_voz = self._describir_condicion_hablada(cons, False, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (Modus Tollens)'):
                            hubo_cambios = True
                elif op == '∨':
                    izq, der = ast[1], ast[2]
                    if self._evaluar(izq, hechos) is False:
                        concl = self._extraer_conclusiones(der, True)
                        motivo = self._describir_condicion(izq, False, hechos)
                        motivo_voz = self._describir_condicion_hablada(izq, False, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (Silogismo Disyuntivo)'):
                            hubo_cambios = True
                    if self._evaluar(der, hechos) is False:
                        concl = self._extraer_conclusiones(izq, True)
                        motivo = self._describir_condicion(der, False, hechos)
                        motivo_voz = self._describir_condicion_hablada(der, False, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (Silogismo Disyuntivo)'):
                            hubo_cambios = True
                elif op == '¬' and ast[1][0] == '∧':
                    izq, der = ast[1][1], ast[1][2]
                    if self._evaluar(izq, hechos) is True:
                        concl = self._extraer_conclusiones(der, False)
                        motivo = self._describir_condicion(izq, True, hechos)
                        motivo_voz = self._describir_condicion_hablada(izq, True, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (Negación de Conjunción)'):
                            hubo_cambios = True
                    if self._evaluar(der, hechos) is True:
                        concl = self._extraer_conclusiones(izq, False)
                        motivo = self._describir_condicion(der, True, hechos)
                        motivo_voz = self._describir_condicion_hablada(der, True, hechos)
                        if intentar_aplicar(r, motivo, motivo_voz, concl, ' (Negación de Conjunción)'):
                            hubo_cambios = True

        deducidos = {k: v for k, v in hechos.items() if k not in hechos_iniciales}
        return {
            'hechos_iniciales': hechos_iniciales,
            'origenes_iniciales': origenes,
            'traza': traza,
            'deducidos': deducidos,
            'hechos_finales': hechos,
            'contradicciones': contradicciones,
        }

    # ------------------------------------------------------------------
    # 2. ENCADENAMIENTO HACIA ATRÁS (Backward Chaining)
    # ------------------------------------------------------------------
    def _parsear_meta(self, texto_meta):
        limpio = texto_meta.strip(' .,!¡¿?;:')
        if not limpio:
            raise ValueError('Escribe una meta para demostrar.')

        preparado = limpio.replace('¬', ' no ')
        preparado = preparado.replace('∧', ' y ').replace('∨', ' o ')
        preparado = re.sub(r'\s+', ' ', preparado).strip()

        partes = re.match(
            r'^si\s+(.+?)(?:\s*,\s*entonces\s+|\s+entonces\s+|\s*,\s*)(.+?)$',
            preparado, flags=re.I | re.S
        )
        if partes:
            ant, cons = (s.strip(' .,!¡¿?;:') for s in partes.groups())
            ast = ('→', AnalizadorRecursivo(ant).leer(), AnalizadorRecursivo(cons).leer())
        else:
            ast = AnalizadorRecursivo(preparado).leer()

        def validar(nodo):
            if nodo[0] == 'atomo':
                self._id_atomo(nodo[1])
            elif nodo[0] == '¬':
                validar(nodo[1])
            else:
                validar(nodo[1])
                validar(nodo[2])

        validar(ast)
        return ast

    def _candidatas_para_literal(self, atom_id, valor_objetivo, reglas_inf):
        directas = []
        indirectas = []

        for r in reglas_inf:
            ast = r['ast']
            op = ast[0]
            if op == '→':
                ant, cons = ast[1], ast[2]
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(cons, True):
                    directas.append((r, 'Modus Ponens', ant, True))
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(ant, False):
                    indirectas.append((r, 'Modus Tollens', cons, False))
            elif op == '↔':
                izq, der = ast[1], ast[2]
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(der, True):
                    directas.append((r, 'Equivalencia ↔', izq, True))
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(izq, True):
                    directas.append((r, 'Equivalencia ↔', der, True))
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(der, False):
                    directas.append((r, 'Equivalencia ↔', izq, False))
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(izq, False):
                    directas.append((r, 'Equivalencia ↔', der, False))
            elif op == '∨':
                izq, der = ast[1], ast[2]
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(der, True):
                    indirectas.append((r, 'Silogismo Disyuntivo', izq, False))
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(izq, True):
                    indirectas.append((r, 'Silogismo Disyuntivo', der, False))
            elif op == '¬' and ast[1][0] == '∧':
                izq, der = ast[1][1], ast[1][2]
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(der, False):
                    indirectas.append((r, 'Negación de Conjunción', izq, True))
                if (atom_id, valor_objetivo) in self._extraer_conclusiones(izq, False):
                    indirectas.append((r, 'Negación de Conjunción', der, True))

        return directas + indirectas

    def encadenamiento_atras(self, texto_meta):
        ast_meta = self._parsear_meta(texto_meta)
        hechos_ini, origenes_ini, reglas_inf, _ = self._extraer_hechos_iniciales()

        def demostrar(nodo, valor_esperado, visitados):
            op = nodo[0]

            if op == '¬':
                return demostrar(nodo[1], not valor_esperado, visitados)

            if op == 'atomo':
                aid = self._id_atomo(nodo[1])
                etiqueta = self._etiqueta_literal(aid, valor_esperado)
                hablada = self._etiqueta_hablada(aid, valor_esperado)
                clave = (aid, valor_esperado)

                if aid in hechos_ini and hechos_ini[aid] == valor_esperado:
                    regla_h = origenes_ini[aid]
                    num_r = regla_h['id'].replace('R', 'la regla ')
                    return True, {
                        'meta': etiqueta,
                        'hablada': hablada,
                        'exito': True,
                        'motivo': f'Hecho directo en {regla_h["id"]} ({regla_h["expresion"]})',
                        'voz_paso': f'{hablada}, lo cual es un hecho directo en {num_r}',
                        'hijos': [],
                    }

                if clave in visitados:
                    return False, {
                        'meta': etiqueta,
                        'hablada': hablada,
                        'exito': False,
                        'motivo': 'Ciclo detectado en el razonamiento',
                        'voz_paso': '',
                        'hijos': [],
                    }

                nuevos_visitados = visitados | {clave}
                candidatas = self._candidatas_para_literal(aid, valor_esperado, reglas_inf)
                intentos_fallidos = []

                for regla, tipo, sub_ast, sub_val in candidatas:
                    ok, sub_arbol = demostrar(sub_ast, sub_val, nuevos_visitados)
                    nodo_regla = {
                        'meta': f'Regla {regla["id"]}: {regla["expresion"]} [{tipo}]',
                        'hablada': '',
                        'exito': ok,
                        'motivo': '',
                        'voz_paso': '',
                        'hijos': [sub_arbol],
                    }
                    if ok:
                        num_r = regla['id'].replace('R', 'la regla ')
                        return True, {
                            'meta': etiqueta,
                            'hablada': hablada,
                            'exito': True,
                            'motivo': f'Demostrado mediante {regla["id"]} ({tipo})',
                            'voz_paso': f'{hablada} se demuestra mediante {num_r}, porque {sub_arbol["voz_paso"]}',
                            'hijos': [nodo_regla],
                        }
                    intentos_fallidos.append(nodo_regla)

                if aid in hechos_ini and hechos_ini[aid] != valor_esperado:
                    regla_op = origenes_ini[aid]
                    motivo_fallo = (
                        f'En la base consta lo contrario ({regla_op["id"]}: '
                        f'{self._etiqueta_literal(aid, hechos_ini[aid])})'
                    )
                elif intentos_fallidos:
                    motivo_fallo = 'Ninguna regla aplicable pudo satisfacer sus submetas'
                else:
                    motivo_fallo = 'No es un hecho conocido ni hay regla que lo concluya'

                return False, {
                    'meta': etiqueta,
                    'hablada': hablada,
                    'exito': False,
                    'motivo': motivo_fallo,
                    'voz_paso': '',
                    'hijos': intentos_fallidos,
                }

            formula_meta = f'{self._formula(nodo)} = {"V" if valor_esperado else "F"}'

            if (op == '∧' and valor_esperado) or (op == '∨' and not valor_esperado):
                ok1, a1 = demostrar(nodo[1], valor_esperado, visitados)
                ok2, a2 = demostrar(nodo[2], valor_esperado, visitados)
                ok = ok1 and ok2
                return ok, {
                    'meta': formula_meta,
                    'hablada': formula_meta,
                    'exito': ok,
                    'motivo': 'Ambas submetas se cumplen' if ok else 'Falta demostrar al menos una submeta',
                    'voz_paso': f'{a1["voz_paso"]} y además {a2["voz_paso"]}' if ok else '',
                    'hijos': [a1, a2],
                }

            if (op == '∨' and valor_esperado) or (op == '∧' and not valor_esperado):
                ok1, a1 = demostrar(nodo[1], valor_esperado, visitados)
                if ok1:
                    return True, {
                        'meta': formula_meta,
                        'hablada': formula_meta,
                        'exito': True,
                        'motivo': 'Se cumplió la rama izquierda',
                        'voz_paso': a1['voz_paso'],
                        'hijos': [a1],
                    }
                ok2, a2 = demostrar(nodo[2], valor_esperado, visitados)
                if ok2:
                    return True, {
                        'meta': formula_meta,
                        'hablada': formula_meta,
                        'exito': True,
                        'motivo': 'Se cumplió la rama derecha',
                        'voz_paso': a2['voz_paso'],
                        'hijos': [a2],
                    }
                return False, {
                    'meta': formula_meta,
                    'hablada': formula_meta,
                    'exito': False,
                    'motivo': 'No se pudo demostrar ninguna alternativa',
                    'voz_paso': '',
                    'hijos': [a1, a2],
                }

            if op == '→':
                if valor_esperado:
                    ok1, a1 = demostrar(nodo[1], False, visitados)
                    if ok1:
                        return True, {'meta': formula_meta, 'hablada': formula_meta, 'exito': True, 'motivo': 'Antecedente falso', 'voz_paso': a1['voz_paso'], 'hijos': [a1]}
                    ok2, a2 = demostrar(nodo[2], True, visitados)
                    if ok2:
                        return True, {'meta': formula_meta, 'hablada': formula_meta, 'exito': True, 'motivo': 'Consecuente verdadero', 'voz_paso': a2['voz_paso'], 'hijos': [a2]}
                    return False, {'meta': formula_meta, 'hablada': formula_meta, 'exito': False, 'motivo': 'Implicación no demostrable', 'voz_paso': '', 'hijos': [a1, a2]}
                else:
                    ok1, a1 = demostrar(nodo[1], True, visitados)
                    ok2, a2 = demostrar(nodo[2], False, visitados)
                    ok = ok1 and ok2
                    return ok, {'meta': formula_meta, 'hablada': formula_meta, 'exito': ok, 'motivo': 'Negación de implicación', 'voz_paso': f'{a1["voz_paso"]} y {a2["voz_paso"]}' if ok else '', 'hijos': [a1, a2]}

            if op == '↔':
                pares = [(True, True), (False, False)] if valor_esperado else [(True, False), (False, True)]
                intentos = []
                for v1, v2 in pares:
                    ok1, a1 = demostrar(nodo[1], v1, visitados)
                    ok2, a2 = demostrar(nodo[2], v2, visitados)
                    if ok1 and ok2:
                        return True, {'meta': formula_meta, 'hablada': formula_meta, 'exito': True, 'motivo': 'Equivalencia demostrada', 'voz_paso': f'{a1["voz_paso"]} y {a2["voz_paso"]}', 'hijos': [a1, a2]}
                    intentos.extend([a1, a2])
                return False, {'meta': formula_meta, 'hablada': formula_meta, 'exito': False, 'motivo': 'Equivalencia no demostrable', 'voz_paso': '', 'hijos': intentos}

            return False, {'meta': formula_meta, 'hablada': formula_meta, 'exito': False, 'motivo': 'Estructura no soportada', 'voz_paso': '', 'hijos': []}

        demostrado, arbol = demostrar(ast_meta, True, frozenset())

        negacion_demostrada = False
        if not demostrado:
            negacion_demostrada, _ = demostrar(ast_meta, False, frozenset())

        return {
            'meta_texto': texto_meta.strip(),
            'meta_formula': self._formula(ast_meta),
            'demostrado': demostrado,
            'negacion_demostrada': negacion_demostrada,
            'arbol': arbol,
        }


# ======================================================================
# 3. INTERFAZ DE VOZ (SpeechRecognition + sounddevice + SAPI5 / pyttsx3)
# ======================================================================
class ControladorVoz:
    """Gestiona dictado por micrófono (STT) y respuesta hablada (TTS) sin bloqueos."""

    def __init__(self, app_tk: tk.Tk):
        self.app = app_tk
        self.voz_activa = True
        self.escuchando = False
        self._cerrado = False

        self._cola_tts = queue.Queue()
        self._sapi_speaker = None
        self._lock_tts = threading.Lock()
        self._reconocedor = sr.Recognizer() if sr is not None else None

        if self.tts_disponible:
            threading.Thread(target=self._bucle_tts, daemon=True).start()

    @property
    def stt_disponible(self):
        return sr is not None

    @property
    def tts_disponible(self):
        return (win32_client is not None) or (pyttsx3 is not None)

    def _notificar_estado(self, texto):
        if not self._cerrado:
            self.app.after(0, lambda: self.app.actualizar_estado_voz(texto))

    def _seleccionar_voz_es_pyttsx3(self, engine):
        for v in engine.getProperty('voices'):
            info = f"{getattr(v, 'name', '')} {' '.join(str(x) for x in getattr(v, 'languages', []))}".lower()
            if any(k in info for k in ('spanish', 'español', 'es_', 'es-', 'sabina', 'helena', 'raul')):
                engine.setProperty('voice', v.id)
                break
        engine.setProperty('rate', 175)

    def _bucle_tts(self):
        if pythoncom is not None:
            try:
                pythoncom.CoInitialize()
            except Exception:
                pass

        # En Windows, SAPI.SpVoice directo evita el bloqueo de runAndWait() de pyttsx3
        if win32_client is not None:
            try:
                speaker = win32_client.Dispatch('SAPI.SpVoice')
                for v in speaker.GetVoices():
                    desc = v.GetDescription().lower()
                    if any(k in desc for k in ('spanish', 'español', 'sabina', 'helena', 'raul', 'es-')):
                        speaker.Voice = v
                        break
                speaker.Rate = 1
                with self._lock_tts:
                    self._sapi_speaker = speaker
            except Exception:
                self._sapi_speaker = None

        while not self._cerrado:
            try:
                texto = self._cola_tts.get(timeout=0.25)
            except queue.Empty:
                continue

            if texto is None:
                break
            if not self.voz_activa:
                continue

            self._notificar_estado('🔊 Hablando...')

            if self._sapi_speaker is not None:
                try:
                    # 1 = SVSFlagsAsync, 2 = SVSFPurgeBeforeSpeak
                    self._sapi_speaker.Speak(texto, 1 | 2)
                    # Esperar mientras habla (RunningState == 2), cortando si llega otro mensaje
                    while (
                        not self._cerrado
                        and self.voz_activa
                        and self._cola_tts.empty()
                        and self._sapi_speaker.Status.RunningState == 2
                    ):
                        time.sleep(0.06)
                except Exception:
                    pass
            elif pyttsx3 is not None:
                # Respaldo multiplataforma: instancia limpia por locución para evitar bloqueos COM
                try:
                    engine = pyttsx3.init()
                    self._seleccionar_voz_es_pyttsx3(engine)
                    engine.say(texto)
                    engine.runAndWait()
                    del engine
                except Exception:
                    pass

            if not self.escuchando and self._cola_tts.empty():
                self._notificar_estado('Voz lista' if self.voz_activa else 'Voz silenciada')

    def hablar(self, texto, interrumpir=True):
        if not self.voz_activa or not self.tts_disponible or not texto:
            return
        if interrumpir:
            while not self._cola_tts.empty():
                try:
                    self._cola_tts.get_nowait()
                except queue.Empty:
                    break
        limpio = self._preparar_texto_voz(texto)
        if limpio:
            self._cola_tts.put(limpio)

    def detener_habla(self):
        while not self._cola_tts.empty():
            try:
                self._cola_tts.get_nowait()
            except queue.Empty:
                break
        with self._lock_tts:
            if self._sapi_speaker is not None:
                try:
                    # Purgar buffer actual inmediatamente
                    self._sapi_speaker.Speak('', 1 | 2)
                except Exception:
                    pass
        if not self.escuchando:
            self._notificar_estado('Voz lista' if self.voz_activa else 'Voz silenciada')

    def cerrar(self):
        self._cerrado = True
        self.detener_habla()
        self._cola_tts.put(None)

    @staticmethod
    def _preparar_texto_voz(texto):
        t = re.sub(r'\bR(\d+)\b', r'Regla \1', texto)
        t = t.replace('→', ' implica ')
        t = t.replace('↔', ' si y solo si ')
        t = t.replace('∧', ' y ')
        t = t.replace('∨', ' o ')
        t = t.replace('¬', ' no ')
        t = t.replace('"', '')
        return re.sub(r'\s+', ' ', t).strip()

    @staticmethod
    def normalizar_dictado(texto):
        t = texto.strip()
        t = re.sub(r'\b(?:abre|abrir)\s+par[eé]ntesis\b', ' ( ', t, flags=re.I)
        t = re.sub(r'\b(?:cierra|cerrar)\s+par[eé]ntesis\b', ' ) ', t, flags=re.I)
        return re.sub(r'\s+', ' ', t).strip()

    @staticmethod
    def extraer_meta_dictada(texto):
        t = ControladorVoz.normalizar_dictado(texto).strip(' ¿?¡!.,;')
        patrones = [
            r'^(?:pregunta|preguntar)\s+(?:si\s+)?(.+)$',
            r'^(?:demuestra|demostrar|comprueba|comprobar|verifica|verificar)\s+(?:que\s+|si\s+)?(.+)$',
            r'^(?:es\s+verdad\s+que|es\s+cierto\s+que|dime\s+si|se\s+puede\s+demostrar\s+(?:que\s+|si\s+)?|puedo\s+saber\s+si)\s+(.+)$',
            r'^meta\s*[:\-]?\s*(.+)$',
        ]
        for pat in patrones:
            m = re.match(pat, t, flags=re.I)
            if m:
                t = m.group(1).strip(' ¿?¡!.,;')
                break
        return t

    @staticmethod
    def clasificar_comando(texto):
        t = ControladorVoz.normalizar_dictado(texto)
        norm = normalizar(t)

        if re.search(
            r'\b(?:encadenamiento\s+(?:hacia\s+)?adelante|deduce\s+todo|deducir\s+todo|'
            r'que\s+puedes\s+concluir|que\s+se\s+deduce|ejecuta\s+(?:la\s+)?inferencia|'
            r'analiza\s+los\s+hechos)\b',
            norm
        ):
            return 'adelante', ''

        if re.match(
            r'^(?:pregunta|demuestra|comprueba|verifica|es\s+verdad|es\s+cierto|'
            r'dime\s+si|se\s+puede\s+demostrar|puedo\s+saber\s+si|meta)\b',
            norm
        ):
            return 'atras', ControladorVoz.extraer_meta_dictada(t)

        return 'agregar', t

    def _capturar_audio_sounddevice(self):
        samplerate = 16000
        blocksize = 1600  # 0.1 s por bloque
        chunks_calibracion = 5
        max_espera_inicio = 60   # 6.0 s esperando que empiece a hablar
        max_duracion = 130       # 13.0 s máximo por frase
        silencio_fin = 12        # 1.2 s de silencio para finalizar

        frames = []
        pre_buffer = deque(maxlen=4)
        energias_ruido = []
        hablando = False
        bloques_silencio = 0
        umbral = 400.0

        with sd.RawInputStream(samplerate=samplerate, blocksize=blocksize,
                               dtype='int16', channels=1) as stream:
            self._notificar_estado('🎙 Calibrando ruido ambiente...')
            for idx in range(max_duracion):
                if self._cerrado:
                    return None
                raw_buf, _ = stream.read(blocksize)
                raw_bytes = bytes(raw_buf)

                muestras = array.array('h')
                muestras.frombytes(raw_bytes)
                rms = math.sqrt(sum(m * m for m in muestras) / len(muestras)) if muestras else 0.0

                if idx < chunks_calibracion:
                    energias_ruido.append(rms)
                    pre_buffer.append(raw_bytes)
                    if idx == chunks_calibracion - 1:
                        promedio = sum(energias_ruido) / len(energias_ruido)
                        umbral = min(max(320.0, promedio * 2.2), 2800.0)
                        self._notificar_estado('🎙 Escuchando... habla ahora')
                    continue

                if not hablando:
                    pre_buffer.append(raw_bytes)
                    if rms > umbral:
                        hablando = True
                        frames.extend(pre_buffer)
                        bloques_silencio = 0
                    elif idx >= max_espera_inicio:
                        raise TimeoutError('No se detectó voz. Intenta hablar más cerca del micrófono.')
                else:
                    frames.append(raw_bytes)
                    if rms <= umbral * 0.85:
                        bloques_silencio += 1
                        if bloques_silencio >= silencio_fin:
                            break
                    else:
                        bloques_silencio = 0

        if not frames:
            raise TimeoutError('No se capturó audio suficiente.')

        return sr.AudioData(b''.join(frames), samplerate, 2)

    def _capturar_audio_pyaudio(self):
        with sr.Microphone() as source:
            self._notificar_estado('🎙 Calibrando ruido ambiente...')
            self._reconocedor.adjust_for_ambient_noise(source, duration=0.5)
            self._notificar_estado('🎙 Escuchando... habla ahora')
            return self._reconocedor.listen(source, timeout=6, phrase_time_limit=12)

    def escuchar_async(self, al_terminar, al_error):
        if not self.stt_disponible:
            al_error('No está instalada la librería SpeechRecognition.')
            return
        if self.escuchando:
            return

        self.detener_habla()
        self.escuchando = True

        def tarea():
            try:
                if sd is not None:
                    audio = self._capturar_audio_sounddevice()
                else:
                    audio = self._capturar_audio_pyaudio()

                if audio is None or self._cerrado:
                    return

                self._notificar_estado('⏳ Transcribiendo voz...')
                texto = self._reconocedor.recognize_google(audio, language='es-MX')
                if not self._cerrado:
                    self.app.after(0, lambda: al_terminar(texto))
            except sr.WaitTimeoutError:
                if not self._cerrado:
                    self.app.after(0, lambda: al_error('Tiempo de espera agotado: no se escuchó voz.'))
            except TimeoutError as exc:
                if not self._cerrado:
                    self.app.after(0, lambda: al_error(str(exc)))
            except sr.UnknownValueError:
                if not self._cerrado:
                    self.app.after(0, lambda: al_error('No se pudo entender lo que dijiste. Intenta de nuevo.'))
            except sr.RequestError as exc:
                if not self._cerrado:
                    self.app.after(0, lambda: al_error(f'Error de conexión con el servicio de voz: {exc}'))
            except Exception as exc:
                if not self._cerrado:
                    self.app.after(0, lambda: al_error(f'Error de micrófono: {exc}'))
            finally:
                self.escuchando = False
                self._notificar_estado('Voz lista' if self.voz_activa else 'Voz silenciada')

        threading.Thread(target=tarea, daemon=True).start()


class Aplicacion(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Identificador de reglas lógicas y Motor de Inferencia')
        self.geometry('1120x780')
        self.minsize(880, 640)
        self.configure(bg='#edf7ee')
        self.base = BaseConocimiento()
        self.motor = MotorInferencia(self.base)
        self.voz = ControladorVoz(self)
        self._silenciar_evento_tab = False
        self.protocol('WM_DELETE_WINDOW', self._al_cerrar)

        estilo = ttk.Style(self)
        estilo.theme_use('clam')
        estilo.configure('TButton', font=('Segoe UI', 10), padding=8, background='#c7e8ce', foreground='#14452b')
        estilo.configure('Voz.TButton', font=('Segoe UI', 10, 'bold'), padding=8, background='#b8e0d2', foreground='#0f3d2e')
        estilo.configure('Treeview', font=('Segoe UI', 10), rowheight=25)
        estilo.configure('Treeview.Heading', font=('Segoe UI', 10, 'bold'), background='#b0dbbb')

        encabezado = tk.Frame(self, bg='#185c37')
        encabezado.pack(fill='x')
        tk.Label(encabezado, text='ANALIZADOR LÓGICO Y MOTOR DE INFERENCIA', bg='#185c37', fg='white',
                 font=('Segoe UI', 17, 'bold'), pady=12, padx=20).pack(side='left')

        # Barra de estado de voz en el encabezado
        panel_voz_header = tk.Frame(encabezado, bg='#185c37', padx=16)
        panel_voz_header.pack(side='right')

        self.var_voz_activa = tk.BooleanVar(value=True)
        tk.Checkbutton(
            panel_voz_header, text='🔊 Voz activa', variable=self.var_voz_activa,
            command=self._toggle_voz, bg='#185c37', fg='white', selectcolor='#14452b',
            activebackground='#185c37', activeforeground='white', font=('Segoe UI', 10, 'bold')
        ).pack(side='left', padx=(0, 8))

        tk.Button(
            panel_voz_header, text='⏹ Silenciar', command=self.voz.detener_habla,
            bg='#257a4b', fg='white', relief='flat', font=('Segoe UI', 9, 'bold'), padx=8, pady=3
        ).pack(side='left', padx=(0, 10))

        self.lbl_estado_voz = tk.Label(
            panel_voz_header, text='Voz lista', bg='#114227', fg='#b7f0cc',
            font=('Segoe UI', 9, 'bold'), padx=10, pady=4
        )
        self.lbl_estado_voz.pack(side='left')

        entrada = tk.Frame(self, bg='#edf7ee', padx=20)
        entrada.pack(fill='x', pady=8)
        tk.Label(entrada, text='Escribe o dicta una o varias reglas o hechos (uno por línea):',
                 bg='#edf7ee', font=('Segoe UI', 11, 'bold')).pack(anchor='w')
        self.campo = tk.Text(entrada, height=5, font=('Segoe UI', 11), wrap='word', bd=1, relief='solid')
        self.campo.pack(fill='x', pady=6)
        self.campo.insert(
            '1.0',
            'Si es de día, entonces voy a trabajar.\n'
            'Si voy a trabajar, entonces gano dinero.\n'
            'Es de día.'
        )

        botones = tk.Frame(self, bg='#edf7ee', padx=20)
        botones.pack(fill='x', pady=(0, 8))

        for titulo, accion, estilo_btn in [
            ('Agregar a Base', self.agregar, 'TButton'),
            ('🎙 Dictar Regla / Hecho', self.dictar_regla, 'Voz.TButton'),
            ('🎙 Asistente de Voz', self.asistente_voz, 'Voz.TButton'),
            ('Ver Árbol (Regla)', self.ver_arbol_regla, 'TButton'),
            ('Encad. Adelante', self.ir_adelante, 'TButton'),
            ('Encad. Atrás', self.ir_atras, 'TButton'),
            ('Ayuda', self.ayuda, 'TButton'),
            ('Borrar todo', self.borrar, 'TButton'),
        ]:
            ttk.Button(botones, text=titulo, command=accion, style=estilo_btn).pack(side='left', padx=(0, 6))

        self.panel = ttk.Notebook(self)
        self.panel.pack(fill='both', expand=True, padx=20, pady=10)

        self.hoja_atomos = ttk.Frame(self.panel)
        self.hoja_reglas = ttk.Frame(self.panel)
        self.hoja_adelante = ttk.Frame(self.panel)
        self.hoja_atras = ttk.Frame(self.panel)

        self.panel.add(self.hoja_atomos, text='Átomos (Diccionario)')
        self.panel.add(self.hoja_reglas, text='Base de Conocimiento')
        self.panel.add(self.hoja_adelante, text='Encadenamiento Adelante')
        self.panel.add(self.hoja_atras, text='Encadenamiento Atrás')

        self.tabla_atomos = self.tabla(self.hoja_atomos, ('Letra', 'Proposición Simple'), (80, 700))
        self.tabla_reglas = self.tabla(self.hoja_reglas, ('ID', 'Original', 'Fórmula Lógica'), (60, 450, 400))

        self.tabla_atomos.bind('<<TreeviewSelect>>', self._al_seleccionar_atomo)
        self.tabla_reglas.bind('<<TreeviewSelect>>', self._al_seleccionar_regla)
        self.panel.bind('<<NotebookTabChanged>>', self._al_cambiar_pestana)

        self._construir_hoja_adelante()
        self._construir_hoja_atras()
        self.actualizar()

        self.after(350, self._saludo_inicial)

    def _saludo_inicial(self):
        n_reglas = len(self.base.reglas)
        n_atomos = len(self.base.atomos)
        if n_reglas:
            self.voz.hablar(
                f'Analizador lógico listo. Hay {n_reglas} reglas y {n_atomos} átomos en la base de conocimiento.'
            )
        else:
            self.voz.hablar('Analizador lógico listo. La base de conocimiento está vacía.')

    def _al_cerrar(self):
        self.voz.cerrar()
        self.destroy()

    def _toggle_voz(self):
        activo = self.var_voz_activa.get()
        self.voz.voz_activa = activo
        if not activo:
            self.voz.detener_habla()
            self.actualizar_estado_voz('Voz silenciada')
        else:
            self.actualizar_estado_voz('Voz lista')
            self.voz.hablar('Voz activada.')

    def actualizar_estado_voz(self, texto):
        self.lbl_estado_voz.configure(text=texto)

    def _seleccionar_pestana(self, hoja, silenciar=True):
        if silenciar:
            self._silenciar_evento_tab = True
        self.panel.select(hoja)

    def _al_cambiar_pestana(self, _event):
        if self._silenciar_evento_tab:
            self._silenciar_evento_tab = False
            return
        actual = self.panel.select()
        if actual == str(self.hoja_atomos):
            self.voz.hablar(f'Pestaña Átomos. Hay {len(self.base.atomos)} proposiciones simples registradas.')
        elif actual == str(self.hoja_reglas):
            self.voz.hablar(f'Pestaña Base de Conocimiento. Hay {len(self.base.reglas)} reglas o hechos registrados.')
        elif actual == str(self.hoja_adelante):
            self.voz.hablar('Pestaña Encadenamiento hacia adelante.')
        elif actual == str(self.hoja_atras):
            self.voz.hablar('Pestaña Encadenamiento hacia atrás. Escribe o dicta una meta para demostrar.')

    def _al_seleccionar_atomo(self, _event):
        sel = self.tabla_atomos.selection()
        if not sel:
            return
        vals = self.tabla_atomos.item(sel[0]).get('values', ())
        if len(vals) >= 2:
            self.voz.hablar(f'Átomo {vals[0]}: {vals[1]}.')

    def _al_seleccionar_regla(self, _event):
        sel = self.tabla_reglas.selection()
        if not sel:
            return
        vals = self.tabla_reglas.item(sel[0]).get('values', ())
        if len(vals) >= 3:
            self.voz.hablar(f'{vals[0]}: {vals[1]}. Fórmula: {vals[2]}.')

    def _construir_hoja_adelante(self):
        barra = tk.Frame(self.hoja_adelante, bg='#edf7ee', padx=10, pady=8)
        barra.pack(fill='x')
        tk.Label(
            barra,
            text='Deduce automáticamente todo lo posible a partir de los hechos y reglas:',
            bg='#edf7ee', font=('Segoe UI', 10)
        ).pack(side='left')
        ttk.Button(barra, text='Ejecutar Encadenamiento Adelante',
                   command=lambda: self.ejecutar_adelante(hablar=True)).pack(side='right')

        self.salida_adelante = self._crear_area_texto(self.hoja_adelante)

    def _construir_hoja_atras(self):
        barra = tk.Frame(self.hoja_atras, bg='#edf7ee', padx=10, pady=8)
        barra.pack(fill='x')
        tk.Label(barra, text='Meta a demostrar:', bg='#edf7ee',
                 font=('Segoe UI', 10, 'bold')).pack(side='left', padx=(0, 8))

        self.campo_meta = ttk.Combobox(barra, font=('Segoe UI', 11), width=38)
        self.campo_meta.pack(side='left', fill='x', expand=True, padx=(0, 8))
        self.campo_meta.bind('<Return>', lambda _e: self.ejecutar_atras(hablar=True))
        self.campo_meta.bind(
            '<<ComboboxSelected>>',
            lambda _e: self.voz.hablar(f'Meta seleccionada: {self.campo_meta.get().strip(" ¿?¡!.,;")}.')
        )

        ttk.Button(barra, text='🎙 Preguntar Meta', style='Voz.TButton',
                   command=self.dictar_meta).pack(side='right', padx=(6, 0))
        ttk.Button(barra, text='Demostrar Meta',
                   command=lambda: self.ejecutar_atras(hablar=True)).pack(side='right')

        self.salida_atras = self._crear_area_texto(self.hoja_atras)

    def _crear_area_texto(self, padre):
        marco = ttk.Frame(padre)
        marco.pack(fill='both', expand=True, padx=10, pady=(0, 10))
        texto = tk.Text(marco, font=('Consolas', 10), wrap='word', bg='white',
                        bd=1, relief='solid', padx=12, pady=10, state='disabled')
        scroll = ttk.Scrollbar(marco, orient='vertical', command=texto.yview)
        texto.configure(yscrollcommand=scroll.set)
        texto.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')

        texto.tag_configure('titulo', font=('Segoe UI', 11, 'bold'), foreground='#185c37')
        texto.tag_configure('exito', font=('Segoe UI', 11, 'bold'), foreground='#1e7e34')
        texto.tag_configure('fallo', font=('Segoe UI', 11, 'bold'), foreground='#c82333')
        texto.tag_configure('disparo', font=('Consolas', 10, 'bold'), foreground='#0056b3')
        texto.tag_configure('hecho', font=('Consolas', 10), foreground='#155724')
        texto.tag_configure('alerta', font=('Consolas', 10, 'bold'), foreground='#b21f2d')
        texto.tag_configure('muted', font=('Consolas', 10), foreground='#6c757d')
        return texto

    def _escribir_salida(self, widget, lineas):
        widget.configure(state='normal')
        widget.delete('1.0', 'end')
        for texto, tag in lineas:
            if tag:
                widget.insert('end', texto, tag)
            else:
                widget.insert('end', texto)
        widget.configure(state='disabled')

    def tabla(self, padre, columnas, anchos):
        marco = ttk.Frame(padre)
        marco.pack(fill='both', expand=True)
        tabla = ttk.Treeview(marco, columns=columnas, show='headings')
        for nombre, ancho in zip(columnas, anchos):
            tabla.heading(nombre, text=nombre)
            tabla.column(nombre, width=ancho, stretch=True)
        scroll = ttk.Scrollbar(marco, orient='vertical', command=tabla.yview)
        tabla.configure(yscrollcommand=scroll.set)
        tabla.pack(side='left', fill='both', expand=True)
        scroll.pack(side='right', fill='y')
        return tabla

    def actualizar(self):
        for tabla in (self.tabla_atomos, self.tabla_reglas):
            tabla.delete(*tabla.get_children())
        for a in self.base.atomos:
            self.tabla_atomos.insert('', 'end', values=(a['id'], a['texto']))
        for r in self.base.reglas:
            self.tabla_reglas.insert('', 'end', values=(r['id'], r['texto'], r['expresion']))

        sugerencias = []
        for a in self.base.atomos:
            sugerencias.append(f'¿{a["texto"]}?')
            sugerencias.append(f'¿no {a["texto"]}?')
        self.campo_meta['values'] = sugerencias

    # ------------------------------------------------------------------
    # Acciones de Voz
    # ------------------------------------------------------------------
    def _error_voz(self, mensaje):
        self.voz.hablar(mensaje)
        messagebox.showwarning('Reconocimiento de Voz', mensaje)

    def _registrar_texto_hablado(self, texto_crudo):
        regla_txt = self.voz.normalizar_dictado(texto_crudo)
        if regla_txt:
            regla_txt = regla_txt[0].upper() + regla_txt[1:]
        self.campo.delete('1.0', 'end')
        self.campo.insert('1.0', regla_txt)
        try:
            total_antes = len(self.base.reglas)
            regla = self.base.agregar(regla_txt)
            self.actualizar()
            self.campo.delete('1.0', 'end')
            if regla:
                if len(self.base.reglas) > total_antes:
                    self.voz.hablar(f'Agregado como {regla["id"]}: {regla_txt}.')
                else:
                    self.voz.hablar(f'Esa regla ya existía en la base como {regla["id"]}.')
        except (ValueError, OSError) as exc:
            self.voz.hablar(f'No se pudo agregar: {exc}')
            messagebox.showerror('Error en regla dictada', f'Texto escuchado: "{regla_txt}"\n\n{exc}')

    def dictar_regla(self):
        self.voz.escuchar_async(self._registrar_texto_hablado, self._error_voz)

    def dictar_meta(self):
        def al_recibir(texto_crudo):
            meta = self.voz.extraer_meta_dictada(texto_crudo)
            self._seleccionar_pestana(self.hoja_atras, silenciar=True)
            self.campo_meta.set(f'¿{meta}?')
            self.ejecutar_atras(hablar=True)

        self.voz.escuchar_async(al_recibir, self._error_voz)

    def asistente_voz(self):
        def al_recibir(texto_crudo):
            accion, contenido = self.voz.clasificar_comando(texto_crudo)
            if accion == 'adelante':
                self._seleccionar_pestana(self.hoja_adelante, silenciar=True)
                self.ejecutar_adelante(hablar=True)
            elif accion == 'atras':
                self._seleccionar_pestana(self.hoja_atras, silenciar=True)
                self.campo_meta.set(f'¿{contenido}?')
                self.ejecutar_atras(hablar=True)
            else:
                self._registrar_texto_hablado(contenido)

        self.voz.escuchar_async(al_recibir, self._error_voz)

    # ------------------------------------------------------------------
    # Operaciones principales
    # ------------------------------------------------------------------
    def agregar(self):
        texto_completo = self.campo.get('1.0', 'end').strip()
        if not texto_completo:
            self.voz.hablar('Escribe al menos una regla o hecho antes de agregar.')
            messagebox.showwarning('Aviso', 'Escribe al menos una regla o hecho.')
            return

        lineas = [linea.strip() for linea in texto_completo.split('\n') if linea.strip()]

        errores = []
        nuevas = []
        duplicadas = []

        for linea in lineas:
            try:
                total_antes = len(self.base.reglas)
                regla = self.base.agregar(linea)
                if regla is not None:
                    if len(self.base.reglas) > total_antes:
                        nuevas.append(regla)
                    else:
                        duplicadas.append(regla)
            except (ValueError, OSError) as exc:
                errores.append(f'"{linea}": {str(exc)}')

        self.actualizar()
        self.campo.delete('1.0', 'end')

        partes_voz = []
        if nuevas:
            detalle = ', '.join(f'{r["id"]}: {r["texto"]}' for r in nuevas)
            partes_voz.append(f'Se agregaron {len(nuevas)} elementos: {detalle}.')
        if duplicadas:
            partes_voz.append(f'{len(duplicadas)} ya existían y se omitieron.')
        if errores:
            partes_voz.append(f'Hubo {len(errores)} errores de sintaxis.')
        if partes_voz:
            self.voz.hablar(' '.join(partes_voz))

        if errores:
            mensaje = "Se agregaron algunas reglas, pero hubo errores en las siguientes:\n\n" + "\n".join(errores)
            messagebox.showerror('Error', mensaje)

    def ir_adelante(self):
        self._seleccionar_pestana(self.hoja_adelante, silenciar=True)
        self.ejecutar_adelante(hablar=True)

    def ir_atras(self):
        self._seleccionar_pestana(self.hoja_atras, silenciar=True)
        self.campo_meta.focus_set()
        if self.campo_meta.get().strip():
            self.ejecutar_atras(hablar=True)
        else:
            self.voz.hablar('Escribe o dicta una meta para demostrar.')

    def ejecutar_adelante(self, hablar=True):
        if not self.base.reglas:
            self.voz.hablar('La base de conocimiento está vacía. Agrega reglas o hechos primero.')
            messagebox.showwarning('Aviso', 'La base de conocimiento está vacía.')
            return

        res = self.motor.encadenamiento_adelante()
        lineas = []

        lineas.append(('1. HECHOS INICIALES\n', 'titulo'))
        if res['hechos_iniciales']:
            for aid, val in res['hechos_iniciales'].items():
                reg = res['origenes_iniciales'][aid]
                etq = self.motor._etiqueta_literal(aid, val)
                lineas.append((f'   • {etq}  [desde {reg["id"]}: {reg["expresion"]}]\n', 'hecho'))
        else:
            lineas.append(('   (No hay hechos iniciales registrados en la base)\n', 'muted'))

        lineas.append(('\n2. ORDEN DE DISPARO DE REGLAS\n', 'titulo'))
        if res['traza']:
            for paso in res['traza']:
                lineas.append((f'   {paso["descripcion"]}\n', 'disparo'))
        else:
            lineas.append(('   (No se pudo disparar ninguna regla con los hechos actuales)\n', 'muted'))

        lineas.append(('\n3. NUEVAS CONCLUSIONES DEDUCIDAS\n', 'titulo'))
        if res['deducidos']:
            for aid, val in res['deducidos'].items():
                lineas.append((f'   ✓ {self.motor._etiqueta_literal(aid, val)}\n', 'exito'))
        else:
            lineas.append(('   (No se dedujeron nuevos hechos)\n', 'muted'))

        lineas.append(('\n4. ESTADO FINAL DE HECHOS CONOCIDOS\n', 'titulo'))
        if res['hechos_finales']:
            resumen = ', '.join(
                f'{aid} = {"V" if val else "F"}' for aid, val in res['hechos_finales'].items()
            )
            lineas.append((f'   {resumen}\n', None))
        else:
            lineas.append(('   (Sin hechos conocidos)\n', 'muted'))

        if res['contradicciones']:
            lineas.append(('\n⚠ CONTRADICCIONES DETECTADAS\n', 'alerta'))
            for c in res['contradicciones']:
                lineas.append((f'   • {c}\n', 'alerta'))

        self._escribir_salida(self.salida_adelante, lineas)

        if hablar:
            narracion = ['Encadenamiento hacia adelante.']
            if res['hechos_iniciales']:
                hechos_txt = ', '.join(
                    self.motor._etiqueta_hablada(a, v) for a, v in res['hechos_iniciales'].items()
                )
                narracion.append(f'Hechos iniciales: {hechos_txt}.')
            else:
                narracion.append('No hay hechos iniciales.')

            if res['traza']:
                for paso in res['traza']:
                    narracion.append(paso['voz'])
            else:
                narracion.append('No se disparó ninguna regla ni se dedujeron hechos nuevos.')

            if res['contradicciones']:
                narracion.append('Advertencia: se detectaron contradicciones en la base de conocimiento.')

            self.voz.hablar(' '.join(narracion))

    def ejecutar_atras(self, hablar=True):
        if not self.base.reglas:
            self.voz.hablar('La base de conocimiento está vacía.')
            messagebox.showwarning('Aviso', 'La base de conocimiento está vacía.')
            return

        meta = self.campo_meta.get().strip()
        if not meta:
            self.voz.hablar('Escribe o selecciona una meta para demostrar.')
            messagebox.showwarning('Aviso', 'Escribe o selecciona una meta (ej. "¿voy a trabajar?").')
            return

        try:
            res = self.motor.encadenamiento_atras(meta)
        except ValueError as exc:
            if hablar:
                self.voz.hablar(str(exc))
            messagebox.showerror('Meta no válida', str(exc))
            return

        lineas = []
        lineas.append((f'META CONSULTADA: {res["meta_texto"]}   (Fórmula: {res["meta_formula"]})\n', 'titulo'))

        if res['demostrado']:
            lineas.append(('RESULTADO: ✓ SÍ SE PUEDE DEMOSTRAR\n\n', 'exito'))
        else:
            lineas.append(('RESULTADO: ✗ NO SE PUEDE DEMOSTRAR\n', 'fallo'))
            if res['negacion_demostrada']:
                lineas.append(('   Nota: La base de conocimiento sí permite demostrar su NEGACIÓN.\n', 'alerta'))
            lineas.append(('\n', None))

        lineas.append(('CADENA DE REGLAS Y SUBMETAS:\n', 'titulo'))

        def renderizar_arbol(nodo, prefijo='', es_ultimo=True, es_raiz=True):
            conector = '' if es_raiz else ('└─ ' if es_ultimo else '├─ ')
            marca = '✓' if nodo['exito'] else '✗'
            motivo = f'  — {nodo["motivo"]}' if nodo['motivo'] else ''
            tag = 'hecho' if nodo['exito'] else 'alerta'
            if nodo['meta'].startswith('Regla '):
                tag = 'disparo' if nodo['exito'] else 'muted'
            lineas.append((f'{prefijo}{conector}[{marca}] {nodo["meta"]}{motivo}\n', tag))

            nuevo_prefijo = '' if es_raiz else prefijo + ('   ' if es_ultimo else '│  ')
            hijos = nodo.get('hijos', [])
            for i, hijo in enumerate(hijos):
                renderizar_arbol(hijo, nuevo_prefijo, i == len(hijos) - 1, False)

        renderizar_arbol(res['arbol'])
        self._escribir_salida(self.salida_atras, lineas)

        if hablar:
            meta_limpia = res['meta_texto'].strip(' ¿?¡!.,;')
            if res['demostrado']:
                justificacion = res['arbol'].get('voz_paso', '')
                if justificacion:
                    self.voz.hablar(f'Sí, se puede demostrar que {meta_limpia}. Justificación: {justificacion}.')
                else:
                    self.voz.hablar(f'Sí, se puede demostrar que {meta_limpia}.')
            else:
                extra = ' De hecho, la base de conocimiento demuestra su negación.' if res['negacion_demostrada'] else ''
                self.voz.hablar(f'No, no se puede demostrar que {meta_limpia} con la información actual.{extra}')

    def ver_arbol_regla(self):
        seleccion = self.tabla_reglas.selection()
        if not seleccion:
            self.voz.hablar('Selecciona una regla de la base de conocimiento primero.')
            messagebox.showwarning('Aviso', 'Selecciona una regla de la Base de Conocimiento primero.')
            return

        item = self.tabla_reglas.item(seleccion[0])
        id_regla = item['values'][0]

        regla_obj = None
        for r in self.base.reglas:
            if r['id'] == id_regla:
                regla_obj = r
                break

        if not regla_obj or not regla_obj.get('ast'):
            return

        ast_objetivo = regla_obj['ast']
        self.voz.hablar(
            f'Mostrando el árbol sintáctico de {id_regla}: {regla_obj["texto"]}. '
            f'Fórmula: {regla_obj["expresion"]}.'
        )

        vent = tk.Toplevel(self)
        vent.title(f'Árbol Sintáctico - Regla {id_regla}')
        vent.geometry('800x600')
        vent.configure(bg='white')
        vent.protocol(
            'WM_DELETE_WINDOW',
            lambda: (self.voz.hablar(f'Árbol sintáctico de {id_regla} cerrado.'), vent.destroy())
        )

        canvas = tk.Canvas(vent, bg='white', highlightthickness=0)
        canvas.pack(fill='both', expand=True)

        def dibujar_nodo(nodo, x, y, dx):
            if nodo[0] == 'atomo':
                canvas.create_oval(x-20, y-15, x+20, y+15, fill="#d4edda", outline="#28a745")
                canvas.create_text(x, y, text=self.base.registrar(nodo[1]), font=("Segoe UI", 12, "bold"))
                return
            if nodo[0] == '¬':
                canvas.create_oval(x-15, y-15, x+15, y+15, fill="#f8d7da", outline="#dc3545")
                canvas.create_text(x, y, text='¬', font=("Segoe UI", 12, "bold"))
                canvas.create_line(x, y+15, x, y+50, fill="#6c757d", width=2)
                dibujar_nodo(nodo[1], x, y+65, dx)
                return

            canvas.create_oval(x-20, y-15, x+20, y+15, fill="#cce5ff", outline="#007bff")
            canvas.create_text(x, y, text=nodo[0], font=("Segoe UI", 12, "bold"))

            canvas.create_line(x-10, y+10, x-dx, y+50, fill="#6c757d", width=2)
            canvas.create_line(x+10, y+10, x+dx, y+50, fill="#6c757d", width=2)

            dibujar_nodo(nodo[1], x-dx, y+65, max(40, dx/1.8))
            dibujar_nodo(nodo[2], x+dx, y+65, max(40, dx/1.8))

        canvas.update()
        ancho_canvas = 800
        dibujar_nodo(ast_objetivo, ancho_canvas // 2, 40, ancho_canvas // 4)

    def borrar(self):
        self.voz.hablar('¿Deseas eliminar todas las reglas y hechos?')
        if messagebox.askyesno('Borrar', '¿Eliminar todos los datos?'):
            self.base.borrar_todo()
            self.actualizar()
            self._escribir_salida(self.salida_adelante, [])
            self._escribir_salida(self.salida_atras, [])
            self.campo_meta.set('')
            self.voz.hablar('Se han eliminado todas las reglas y hechos. La base de conocimiento está vacía.')
        else:
            self.voz.hablar('Borrado cancelado.')

    def ayuda(self):
        self.voz.hablar(
            'Mostrando ayuda. Conectivos soportados: y, o, no, si entonces, y si y solo si. '
            'Puedes agregar reglas escritas o dictadas, ejecutar encadenamiento hacia adelante, '
            'demostrar metas hacia atrás o visualizar el árbol sintáctico de cada regla.'
        )
        messagebox.showinfo(
            'Ayuda',
            'Conectivos soportados: "y", "o", "no", "si ... entonces", "si y solo si".\n'
            'Puedes ingresar múltiples reglas o hechos simples (uno por línea).\n\n'
            '• Encadenamiento Adelante: deduce todo lo posible desde los hechos y muestra '
            'el orden en que se dispara cada regla.\n'
            '• Encadenamiento Atrás: escribe o dicta una meta (ej. "¿voy a trabajar?") '
            'para comprobar si se puede demostrar y ver la cadena de reglas/submetas que la justifican.\n'
            '• Interfaz de Voz:\n'
            '   - Dictar Regla / Hecho: habla una regla o hecho para agregarlo.\n'
            '   - Preguntar Meta: dicta una pregunta para demostrarla.\n'
            '   - Asistente de Voz: di "deduce todo", "pregunta si..." o cualquier regla nueva.'
        )


if __name__ == '__main__':
    app = Aplicacion()
    app.mainloop()