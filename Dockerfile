# Image de démonstration publique — pas la façon de travailler sur le projet
# en local (voir README, section Installation, qui reste le chemin normal).
#
# Stateless par choix : à chaque démarrage du conteneur, le corpus de
# démonstration (`scripts/corpus_demo.py`, offres fictives) est reconstruit
# depuis zéro. Ce service ne sert jamais les offres réellement collectées —
# celles-ci restent sur le poste local, jamais publiées — donc reseeder à
# chaque redémarrage est un choix simple et assumé, pas un oubli. Si ce
# conteneur devait un jour servir un vrai corpus persistant, cette commande de
# démarrage devrait changer pour ne peupler que si la base est vide.

FROM python:3.12-slim

WORKDIR /app

COPY requirements*.txt ./
RUN pip install --no-cache-dir \
    -r requirements.txt \
    -r requirements-ml.txt \
    -r requirements-api.txt

COPY . .

EXPOSE 8000

# --sans-service : scripts/demo.py s'arrete apres migrations + corpus de demo
# + indexation, sans lancer son propre servir.py (qui n'ecoute que sur
# 127.0.0.1 par defaut). On lance servir.py nous-memes avec --hote 0.0.0.0,
# necessaire pour qu'un conteneur accepte des connexions externes. $PORT est
# fourni par la plateforme (Render, entre autres) ; 8000 en repli local.
CMD ["sh", "-c", "python scripts/demo.py --sans-service --volume 200 && python scripts/servir.py --hote 0.0.0.0 --port ${PORT:-8000}"]
