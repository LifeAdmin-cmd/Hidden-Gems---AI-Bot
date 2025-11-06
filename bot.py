#!/usr/bin/env python3
import json
import logging
import os
import random
import sys

logging.basicConfig(level=logging.INFO)

# --- Q-Learning Parameter ---
Q_TABLE_FILE = "q_table.json"
LEARNING_RATE = 0.1
DISCOUNT_FACTOR = 0.3
EPSILON = 0.1


def load_q_table():
    if os.path.exists(Q_TABLE_FILE):
        try:
            with open(Q_TABLE_FILE, "r") as f:
                return json.load(f)
        except json.JSONDecodeError:
            # If the file is corrupted, log the error and start fresh
            logging.error("q_table.json is corrupted, starting with a new table.")
            return {}
    return {}  # { "state_str": {"N": 0, "S": 0, ...} }


def save_q_table(q_table):
    """
    Atomically saves the Q-table to prevent corruption from
    interrupted writes.
    """
    # Define a temporary file name
    tmp_file = f"{Q_TABLE_FILE}.tmp"

    try:
        # 1. Write the new data to the temporary file
        with open(tmp_file, "w") as f:
            json.dump(q_table, f)

        # 2. If writing succeeds, replace the real file with the temp file.
        #    This 'replace' operation is atomic (it either works or it doesn't).
        os.replace(tmp_file, Q_TABLE_FILE)

    except Exception as e:
        # Log any errors that happen during saving
        logging.error(f"Error saving Q-table: {e}")
    finally:
        # 3. Just in case, delete the temp file if it still exists
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except Exception as e:
                logging.error(f"Error cleaning up temp Q-table file: {e}")


def get_relative_gem_direction(bot_pos, visible_gems):
    """
    Findet das nächste Juwel und gibt seine relative Richtung
    in 9 Kategorien zurück (z. B. "NORTH_EAST", "HERE", "SOUTH", etc.)
    """
    if not visible_gems:
        return "NO_GEM"

    # 1. Finde die Position des Bots
    bot_x, bot_y = bot_pos

    # 2. Finde das nächste Juwel (mit Manhattan-Distanz)
    nearest_gem = min(
        visible_gems,
        key=lambda g: abs(g["position"][0] - bot_x) + abs(g["position"][1] - bot_y),
    )
    gem_x, gem_y = nearest_gem["position"]

    # 3. Berechne den relativen Vektor (dx, dy)
    dx = gem_x - bot_x
    dy = gem_y - bot_y  # Y=0 ist oben, Y>0 ist unten

    # 4. "Diskretisiere" den Vektor in 9 Richtungen
    if dx > 0:
        dir_x = "EAST"
    elif dx < 0:
        dir_x = "WEST"
    else:
        dir_x = "HERE_X"

    if dy > 0:
        dir_y = "SOUTH"
    elif dy < 0:
        dir_y = "NORTH"
    else:
        dir_y = "HERE_Y"

    # Kombiniere zu einem String (z.B. "NORTH_WEST", "HERE_X_SOUTH")
    # "HERE_X_HERE_Y" bedeutet, dass wir auf dem Juwel stehen
    return f"{dir_y}_{dir_x}"


def get_local_wall_state(bot_pos, visible_walls):
    """
    Prüft die 4 Kacheln direkt neben dem Bot und gibt zurück,
    ob es sich um Wände handelt.
    """
    bot_x, bot_y = bot_pos

    # Wandle die Wand-Liste in ein Set für ultraschnelle Lookups um.
    # Wir müssen Tupel verwenden, da Listen nicht "hashable" sind.
    wall_set = {tuple(w) for w in visible_walls}

    # 1. Prüfe die 4 angrenzenden Kacheln
    has_wall_n = (bot_x, bot_y - 1) in wall_set
    has_wall_s = (bot_x, bot_y + 1) in wall_set
    has_wall_e = (bot_x + 1, bot_y) in wall_set
    has_wall_w = (bot_x - 1, bot_y) in wall_set

    # 2. Erstelle einen String-Schlüssel
    # z.B. "W_N:T_S:F_E:F_W:T" (Wand im Norden und Westen)
    return f"W_N:{has_wall_n}_S:{has_wall_s}_E:{has_wall_e}_W:{has_wall_w}"


def get_state(data):
    """
    Die Hauptfunktion. Wandelt das gesamte JSON-Objekt in EINEN
    einzigen, eindeutigen String-Schlüssel für unsere Q-Tabelle um.
    """
    # 1. Extrahiere die notwendigen Daten aus dem JSON
    bot_pos = data["bot"]
    visible_gems = data["visible_gems"]
    visible_walls = data["wall"]  #

    # 2. Rufe unsere Hilfsfunktionen auf
    gem_direction_state = get_relative_gem_direction(bot_pos, visible_gems)
    wall_state = get_local_wall_state(bot_pos, visible_walls)

    # 3. Kombiniere alles zu unserem finalen Zustandsschlüssel
    # Beispiel: "GEM:NORTH_EAST_WALLS:W_N:T_S:F_E:F_W:T"
    return f"GEM:{gem_direction_state}_WALLS:{wall_state}"


def choose_action(q_table, state):
    """
    Wählt eine Aktion basierend auf Epsilon-Greedy,
    wobei Epsilon vom Zustand abhängt.
    """

    # Bestimme die Erkundungsrate basierend auf dem Zustand
    if "GEM:NO_GEM" in state:
        current_epsilon = 0.15  # Hohe Erkundung beim Suchen
    else:
        current_epsilon = 0.01  # Sehr niedrige Erkundung beim Jagen

    # Epsilon-Greedy-Logik
    if (random.random() < current_epsilon) or (state not in q_table):
        # Exploration: Wähle eine zufällige Aktion
        return random.choice(["N", "S", "E", "W", "WAIT"])
    else:
        # Exploitation: Wähle die beste bekannte Aktion
        return max(q_table[state], key=q_table[state].get)

    # # Epsilon-Greedy:
    # if (random.random() < EPSILON) or (state not in q_table):
    #     return random.choice(["N", "S", "E", "W", "WAIT"])  # Exploration
    # else:
    #     return max(q_table[state], key=q_table[state].get)  # Exploitation


def calculate_reward(prev_data, new_data, prev_action, map_width, map_height):
    """
    Berechnet die Belohnung für die Aktion, die vom prev_state zum new_state geführt hat.
    """
    # Positionen und Juwelen-Sets extrahieren
    bot_pos_prev = tuple(prev_data["bot"])
    bot_pos_new = tuple(new_data["bot"])
    prev_gems = {tuple(g["position"]) for g in prev_data["visible_gems"]}
    new_gems = {tuple(g["position"]) for g in new_data["visible_gems"]}

    # --- 1. Höchste Priorität: Juwel eingesammelt? ---
    if bot_pos_new in prev_gems:
        return 500  # Große positive Belohnung!

    # --- 2. Hohe Priorität: Gegen eine Wand gelaufen? ---
    if prev_action in ["N", "S", "E", "W"] and bot_pos_prev == bot_pos_new:
        return -500  # Große negative Strafe

    # --- 3. Juwel gerade eben entdeckt! ---
    if not prev_gems and new_gems:
        return 5  # Kleine Belohnung für das Finden eines Juwels

    # --- 4. Juwel verloren (aus den Augen verloren) ---
    if prev_gems and not new_gems:
        return -5  # Kleine Strafe für das Verlieren des Ziels

    # --- 5. Standardfall: Juwelen vorher UND nachher sichtbar. Distanz berechnen. ---
    if new_gems and prev_gems:
        nearest_gem_prev_pos = min(
            prev_gems,
            key=lambda g: abs(g[0] - bot_pos_prev[0]) + abs(g[1] - bot_pos_prev[1]),
        )
        nearest_gem_new_pos = min(
            new_gems,
            key=lambda g: abs(g[0] - bot_pos_new[0]) + abs(g[1] - bot_pos_new[1]),
        )

        dist_prev = abs(nearest_gem_prev_pos[0] - bot_pos_prev[0]) + abs(
            nearest_gem_prev_pos[1] - bot_pos_prev[1]
        )
        dist_new = abs(nearest_gem_new_pos[0] - bot_pos_new[0]) + abs(
            nearest_gem_new_pos[1] - bot_pos_new[1]
        )

        if dist_new < dist_prev:
            return 10  # Belohnung: Näher am Juwel
        elif dist_new > dist_prev:
            return -10  # Strafe: Weiter weg vom Juwel
        else:
            return -1  # Seitwärts bewegt oder gewartet (Zeitstrafe)

    # --- 6. KORRIGIERT: Keine Juwelen sichtbar -> Zur Mitte bewegen! ---
    # (Dieser Block war vorher Block 3 und Ihr "Ab zur Mitte"-Block)
    if not new_gems and not prev_gems:
        # print("Ab zur Mitte!", file=sys.stderr) # <-- Wird jetzt funktionieren
        center_x = map_width / 2.0
        center_y = map_height / 2.0

        # Berechne Distanz zur Mitte
        dist_prev = abs(bot_pos_prev[0] - center_x) + abs(bot_pos_prev[1] - center_y)
        dist_new = abs(bot_pos_new[0] - center_x) + abs(bot_pos_new[1] - center_y)

        if dist_new < dist_prev:
            return 5  # Winzige Belohnung fürs Näherkommen an die Mitte
        elif dist_new > dist_prev:
            return -5  # Winzige Strafe fürs Wegbewegen von der Mitte
        elif dist_new == dist_prev:
            return -3  # Standard-Zeitstrafe
        else:
            return -1  # Standard-Zeitstrafe

    # --- 7. Fallback (sollte selten eintreten) ---
    return -1


# --- Haupt-Logik ---
q_table = load_q_table()
prev_state = None
prev_action = None
prev_data = None

# Globale Variablen für die Kartengröße
MAP_WIDTH = None
MAP_HEIGHT = None

try:
    for line in sys.stdin:
        data = json.loads(line)
        current_state = get_state(data)

        if "config" in data:
            MAP_WIDTH = data["config"]["width"]
            MAP_HEIGHT = data["config"]["height"]

        if prev_state is not None:
            # 1. Belohnung für die *letzte* Aktion berechnen
            reward = calculate_reward(
                prev_data=prev_data,
                new_data=data,
                prev_action=prev_action,
                map_width=MAP_WIDTH,
                map_height=MAP_HEIGHT,
            )

            # 2. Q-Tabelle aktualisieren (Die Q-Learning-Formel)
            old_value = q_table.get(prev_state, {}).get(prev_action, 0)

            if "GEM:NO_GEM" in current_state:
                current_discount_factor = 0.01  # Fast keine Zukunftserwartung
            else:
                current_discount_factor = DISCOUNT_FACTOR

            future_best_reward = max(q_table.get(current_state, {}).values(), default=0)

            new_value = old_value + LEARNING_RATE * (
                reward + current_discount_factor * future_best_reward - old_value
            )

            if prev_state not in q_table:
                q_table[prev_state] = {"N": 0, "S": 0, "E": 0, "W": 0, "WAIT": 0}
            q_table[prev_state][prev_action] = new_value

        # 3. Nächste Aktion wählen
        action = choose_action(q_table, current_state)

        # 4. Für den nächsten Tick merken
        prev_state = current_state
        prev_action = action
        prev_data = data

        # 5. Aktion an den Runner senden
        print(action, flush=True)
finally:
    # Das Spiel ist vorbei (stdin wurde geschlossen)
    # Speichere die gelernte Tabelle für die nächste Runde!
    save_q_table(q_table)
