"""More ways for the cabin crew to say their everyday words: their replies to the flight deck in English (two each was
the same "Understood, boarding now." flight after flight), and in the captain's language their calls to the flight deck
and their replies, which were one each (cabin_words.CALLS, cabin_words.REPLIES): said in one of these or as there.

Each keeps what the line says: the number of passengers, the drink, the minutes.
"""

REPLIES: dict[str, tuple[str, ...]] = {
    "ground_boarding": ("Okay, Captain, we'll start bringing them on.", "Boarding it is. I'll let the gate know."),
    "ground_deboarding": ("Thanks, Captain. Doors are opening, we'll get everyone off.", "Will do, letting them off now."),
    "ground_hurry": ("I'll get on to the ramp and hurry them up, Captain.",),
    "ground_not_yet": ("Not quite yet, Captain, the ramp isn't ready for that.",),
    "drink": ("One {drink}, coming up.", "Coming right up, one {drink}.", "Of course, Captain. A {drink} for you."),
    "drink_both": ("Two {drink}s it is.", "No problem, two {drink}s on the way."),
    "drink_delivered": ("Your {drink}, Captain. It's hot, careful.", "There you go, one {drink}. Hot one."),
    "drink_delivered_cold": ("Your {drink}, Captain.", "There you go, one {drink}."),
    "not_diverting": ("Okay, Captain, we carry on. I'll keep you posted.",),
    "descent_noted": ("Thanks for letting us know, Captain. We'll start tidying up.", "Copy, Captain. We'll get the cabin ready."),
    "drinks_delivered": ("Your {drink}, Captain. Both hot, careful.",),
    "drinks_delivered_cold": ("Your {drink}, Captain.",),
    "no_drink": ("Okay. Just give us a call if you change your mind.", "No worries, Captain."),
    "meal": ("Will do. Meals up in a few minutes.", "No problem, I'll heat them up now."),
    "meal_delivered": ("Your meals, Captain. Enjoy.", "Dinner is served, Captain."),
    "boarding_left": ("Around {left} minutes left on the boarding, Captain.",),
    "on_time": ("Right on time so far, Captain.",),
    "behind": ("{minutes} minutes behind so far, Captain.",),
    "no_schedule": ("No departure time for today that I can see, Captain.",),
    "status": ("All quiet back here, Captain. {pax} on board.", "Cabin's fine, Captain. Nothing to report."),
    "count": ("{pax} on board today, Captain.",),
    "prepare_landing": ("Okay, Captain. I'll let you know when we're secure.", "Will do, getting the cabin ready for landing."),
    "prepare_takeoff": ("Will do, Captain. I'll call when we're secure.", "Okay, getting everyone strapped in."),
    "already_secure": ("Already done, Captain, we're secure.",),
    "turbulence": ("Thanks, Captain. We'll stop the service and sit everyone down.", "Okay, I'll get everyone back in their seats."),
    "delay": ("Okay, Captain, I'll make an announcement.", "Thanks, Captain, I'll tell them."),
    "relay": ("I'll pass it on.", "Leave it with me."),
    "thanks": ("No problem.", "Anytime, Captain."),
    "who": ("{name}, Captain, your cabin manager.",),
    "service_start": ("Okay, the trolleys are going out now.", "Starting the service now, Captain."),
    "safety_done": ("Already done, Captain: the safety demo's finished.",),
    "hello": ("Hi Captain, {name} here.", "Yes, Captain? {name} here."),
}

# The crew's calls to the flight deck in the captain's language: written for a man, said by whoever's on (said_by).
CALLS: dict[str, dict[str, tuple[str, ...]]] = {
    "de": {"boarded": ("Captain, {name} hier. Alle {pax} Passagiere sind an Bord, die Kabine ist bereit. Türen schließen, wenn Sie so weit sind.",
                       "Captain, hier ist {name}. Boarding fertig, {pax} Passagiere. Wir sind bereit, wann immer Sie es sind."),
           "secure_takeoff": ("Captain, {name} hier. Kabine für den Start gesichert.", "Kabine ist startbereit, Captain."),
           "secure_landing": ("Captain, {name} hier. Kabine für die Landung gesichert.", "Kabine ist landebereit, Captain."),
           "deboarded": ("Captain, alle Passagiere sind draußen. Danke, schöner Flug.", "Captain, {name} hier. Die Kabine ist leer. Bis zum nächsten Mal."),
           "service_call": ("Captain, {name} hier. Wir starten den Service. Darf ich Ihnen etwas bringen?",)},
    "fr": {"boarded": ("Commandant, c'est {name}. Les {pax} passagers sont à bord, la cabine est prête. On ferme les portes quand vous voulez.",
                       "Commandant, {name}. Embarquement terminé, {pax} passagers. On est prêts de notre côté."),
           "secure_takeoff": ("Commandant, c'est {name}. Cabine parée pour le décollage.", "Cabine parée au décollage, commandant."),
           "secure_landing": ("Commandant, c'est {name}. Cabine parée pour l'atterrissage.", "Cabine parée à l'atterrissage, commandant."),
           "deboarded": ("Commandant, tout le monde est descendu. Merci, beau vol.", "Commandant, c'est {name}. La cabine est vide. À la prochaine."),
           "service_call": ("Commandant, c'est {name}. On commence le service. Je vous apporte quelque chose ?",)},
    "es": {"boarded": ("Comandante, soy {name}. Los {pax} pasajeros están a bordo y la cabina está lista. Cerramos puertas cuando usted diga.",
                       "Comandante, {name}. Embarque terminado, {pax} pasajeros. Por nuestra parte, listos."),
           "secure_takeoff": ("Comandante, soy {name}. Cabina asegurada para el despegue.", "Cabina lista para despegar, comandante."),
           "secure_landing": ("Comandante, soy {name}. Cabina asegurada para el aterrizaje.", "Cabina lista para aterrizar, comandante."),
           "deboarded": ("Comandante, ya han bajado todos. Gracias, buen vuelo.", "Comandante, soy {name}. La cabina está vacía. Hasta la próxima."),
           "service_call": ("Comandante, soy {name}. Empezamos el servicio. ¿Le traigo algo?",)},
    "it": {"boarded": ("Comandante, sono {name}. I {pax} passeggeri sono a bordo e la cabina è pronta. Chiudiamo le porte quando vuole.",
                       "Comandante, {name}. Imbarco completato, {pax} passeggeri. Da parte nostra siamo pronti."),
           "secure_takeoff": ("Comandante, sono {name}. Cabina pronta per il decollo.", "Cabina pronta al decollo, comandante."),
           "secure_landing": ("Comandante, sono {name}. Cabina pronta per l'atterraggio.", "Cabina pronta all'atterraggio, comandante."),
           "deboarded": ("Comandante, sono scesi tutti. Grazie, bel volo.", "Comandante, sono {name}. La cabina è vuota. Alla prossima."),
           "service_call": ("Comandante, sono {name}. Iniziamo il servizio. Le porto qualcosa?",)},
    "pt": {"boarded": ("Comandante, é {name}. Os {pax} passageiros estão a bordo e a cabine está pronta. Fechamos as portas quando quiser.",
                       "Comandante, {name}. Embarque concluído, {pax} passageiros. Da nossa parte, prontos."),
           "secure_takeoff": ("Comandante, é {name}. Cabine segura para a descolagem.", "Cabine pronta para descolar, comandante."),
           "secure_landing": ("Comandante, é {name}. Cabine segura para a aterragem.", "Cabine pronta para aterrar, comandante."),
           "deboarded": ("Comandante, já saíram todos. Obrigado, bom voo.", "Comandante, é {name}. A cabine está vazia. Até à próxima."),
           "service_call": ("Comandante, é {name}. Vamos começar o serviço. Quer alguma coisa?",)},
    "nl": {"boarded": ("Captain, met {name}. Alle {pax} passagiers zijn aan boord en de cabine is klaar. Deuren dicht wanneer je wilt.",
                       "Captain, {name} hier. Boarding klaar, {pax} passagiers. Wij zijn er klaar voor."),
           "secure_takeoff": ("Captain, met {name}. Cabine klaar voor vertrek.", "Cabine is klaar voor de start, captain."),
           "secure_landing": ("Captain, met {name}. Cabine klaar voor de landing.", "Cabine is klaar voor de landing, captain."),
           "deboarded": ("Captain, iedereen is eruit. Bedankt, mooie vlucht.", "Captain, met {name}. De cabine is leeg. Tot de volgende keer."),
           "service_call": ("Captain, met {name}. We beginnen met de service. Zal ik iets brengen?",)},
    "pl": {"boarded": ("Kapitanie, tu {name}. Wszyscy pasażerowie, {pax} osób, są na pokładzie, kabina gotowa. Drzwi zamykamy na sygnał.",
                       "Kapitanie, {name}. Boarding zakończony, {pax} pasażerów. Z naszej strony gotowe."),
           "secure_takeoff": ("Kapitanie, tu {name}. Kabina zabezpieczona do startu.", "Kabina gotowa do startu, kapitanie."),
           "secure_landing": ("Kapitanie, tu {name}. Kabina zabezpieczona do lądowania.", "Kabina gotowa do lądowania, kapitanie."),
           "deboarded": ("Kapitanie, wszyscy wysiedli. Dziękujemy, dobry lot.", "Kapitanie, tu {name}. Kabina pusta. Do następnego razu."),
           "service_call": ("Kapitanie, tu {name}. Zaczynamy serwis. Przynieść coś?",)},
    "sv": {"boarded": ("Kapten, det är {name}. Alla {pax} passagerare är ombord och kabinen är klar. Vi stänger dörrarna när du vill.",
                       "Kapten, {name} här. Boardingen är klar, {pax} passagerare. Vi är redo."),
           "secure_takeoff": ("Kapten, det är {name}. Kabinen är klar för start.", "Kabinen klar för start, kapten."),
           "secure_landing": ("Kapten, det är {name}. Kabinen är klar för landning.", "Kabinen klar för landning, kapten."),
           "deboarded": ("Kapten, alla har gått av. Tack, fin flygning.", "Kapten, det är {name}. Kabinen är tom. Vi ses nästa gång."),
           "service_call": ("Kapten, det är {name}. Vi börjar servicen. Kan jag ta med något?",)},
    "ru": {"boarded": ("Командир, это {name}. Все {pax} пассажиров на борту, салон готов. Двери закрываем по вашей команде.",
                       "Командир, {name}. Посадка закончена, {pax} пассажиров. С нашей стороны всё готово."),
           "secure_takeoff": ("Командир, это {name}. Салон к взлёту готов.", "Салон к взлёту готов, командир."),
           "secure_landing": ("Командир, это {name}. Салон к посадке готов.", "Салон к посадке готов, командир."),
           "deboarded": ("Командир, все пассажиры вышли. Спасибо за полёт.", "Командир, это {name}. Салон пуст. До следующего раза."),
           "service_call": ("Командир, это {name}. Начинаем обслуживание. Вам что-нибудь принести?",)},
    "zh": {"boarded": ("机长，我是{name}。{pax}名旅客已全部登机，客舱准备好了，您说关门就关门。",
                       "机长，{name}。登机完毕，{pax}名旅客。我们这边准备好了。"),
           "secure_takeoff": ("机长，我是{name}。客舱起飞准备完毕。", "客舱可以起飞了，机长。"),
           "secure_landing": ("机长，我是{name}。客舱落地准备完毕。", "客舱可以落地了，机长。"),
           "deboarded": ("机长，旅客都下完了。谢谢，辛苦了。", "机长，我是{name}。客舱已经空了，下次见。"),
           "service_call": ("机长，我是{name}。我们开始服务了，需要给您带点什么吗？",)},
}

# Their replies in the captain's language (cabin_words.REPLIES), a few more ways each for the ones said most.
FOREIGN_REPLIES: dict[str, dict[str, tuple[str, ...]]] = {
    "de": {"thanks": ("Kein Problem!", "Immer gern."), "relay": ("Gebe ich weiter.", "Mache ich."),
           "delay": ("In Ordnung, ich mache eine Durchsage.",), "turbulence": ("Danke, wir setzen alle hin und unterbrechen den Service.",)},
    "fr": {"thanks": ("Avec plaisir !", "De rien."), "relay": ("Je transmets.", "C'est noté."),
           "delay": ("D'accord, je fais une annonce.",), "turbulence": ("Merci, on fait asseoir tout le monde et on arrête le service.",)},
    "es": {"thanks": ("¡Un placer!", "No hay de qué."), "relay": ("Lo transmito.", "Hecho."),
           "delay": ("De acuerdo, hago un anuncio.",), "turbulence": ("Gracias, sentamos a todos y paramos el servicio.",)},
    "it": {"thanks": ("Figurati!", "Di niente."), "relay": ("Lo riferisco.", "Fatto."),
           "delay": ("D'accordo, faccio un annuncio.",), "turbulence": ("Grazie, facciamo sedere tutti e fermiamo il servizio.",)},
    "pt": {"thanks": ("Às ordens!", "Não tem de quê."), "relay": ("Eu passo a mensagem.", "Feito."),
           "delay": ("Combinado, faço um anúncio.",), "turbulence": ("Obrigado, sentamos toda a gente e paramos o serviço.",)},
    "nl": {"thanks": ("Geen probleem!", "Altijd."), "relay": ("Ik geef het door.", "Doe ik."),
           "delay": ("Oké, ik doe een omroep.",), "turbulence": ("Bedankt, iedereen gaat zitten en we stoppen de service.",)},
    "pl": {"thanks": ("Nie ma sprawy!", "Zawsze do usług."), "relay": ("Przekażę.", "Załatwione."),
           "delay": ("Dobrze, zrobię zapowiedź.",), "turbulence": ("Dziękuję, wszyscy siadają i przerywamy serwis.",)},
    "sv": {"thanks": ("Inga problem!", "Så lite."), "relay": ("Jag för det vidare.", "Fixar det."),
           "delay": ("Okej, jag gör ett utrop.",), "turbulence": ("Tack, alla sätter sig och vi stoppar servicen.",)},
    "ru": {"thanks": ("Не за что!", "Всегда пожалуйста."), "relay": ("Передам.", "Сделаем."),
           "delay": ("Хорошо, сделаю объявление.",), "turbulence": ("Спасибо, всех рассаживаем и прекращаем обслуживание.",)},
    "zh": {"thanks": ("不用谢！", "应该的。"), "relay": ("我转告一下。", "好的，交给我。"),
           "delay": ("好的，我来广播。",), "turbulence": ("谢谢，我们让大家坐好，暂停服务。",)},
}


def _merge() -> None:
    from localtc.crew import cabin_lines

    for key, ways in REPLIES.items():
        have = cabin_lines.REPLIES.get(key, ())
        cabin_lines.REPLIES[key] = (*have, *(w for w in ways if w not in have))


_merge()
