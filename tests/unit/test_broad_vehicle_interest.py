from tests.unit.test_lia_v2 import make_agent


async def test_general_vehicle_request_does_not_reuse_previous_powertrain():
    agent = make_agent()
    await agent.turn("synthetic-overview", "B10 REEV")
    answer = await agent.turn("synthetic-overview", "Quero saber de veículos")
    state = agent.sessions[("local", "synthetic-overview")]
    assert state["tool_events"]
    assert "list_vehicles" in str(state["tool_events"])
    assert "C10" in answer.text
    assert "gerador" not in answer.text
    assert state["lead_profile"]["vehicle_id"] == "b10-reev"


async def test_named_model_still_uses_vehicle_context():
    agent = make_agent()
    answer = await agent.turn("synthetic-specific", "Quero conhecer o B10 BEV")
    assert "C10" not in answer.text


async def test_repeat_greeting_with_known_name_is_not_identical():
    agent = make_agent()
    await agent.turn("synthetic-greeting", "Oi")
    await agent.turn("synthetic-greeting", "Pessoa Sintetica")
    first = await agent.turn("synthetic-greeting", "Oi")
    second = await agent.turn("synthetic-greeting", "Oi")
    assert first.text != second.text


async def test_both_answers_the_usage_question_without_resetting_vehicle_discovery():
    agent = make_agent()
    conversation = "synthetic-mixed-use"
    await agent.turn(conversation, "Oi")
    await agent.turn(conversation, "Pessoa Sintetica")
    overview = await agent.turn(conversation, "quero saber de veiculos")
    assert "dia a dia ou para viagens?" in overview.text

    response = await agent.turn(conversation, "os dois")
    profile = agent.sessions[("local", conversation)]["lead_profile"]

    assert {"urbano", "viagens"} <= set(profile["use_contexts"])
    assert "dia a dia" in response.text and "viagens" in response.text
    assert "recarga" in response.text or "recarregar" in response.text
    assert response.text.count("?") == 1
    assert not response.handoff_required


async def test_comparison_after_mixed_use_and_trade_in_offers_grounded_guidance():
    agent = make_agent()
    conversation = "synthetic-comparison"
    for message in (
        "quero saber de veiculos",
        "os dois",
        "vale a pena comprar esse carro?",
        "economia e valorizar meu usado",
    ):
        answer = await agent.turn(conversation, message)
    assert "avaliação" in answer.text and "presencialmente" in answer.text
    answer = await agent.turn(
        conversation, "então qual seria a melhor opção em custo benefício"
    )
    assert "recarga" in answer.text and "presencialmente" in answer.text
    assert answer.source_ids
    assert not answer.handoff_required


async def test_unrelated_request_returns_to_vehicle_scope_without_answering_it():
    agent = make_agent()
    answer = await agent.turn("synthetic-scope", "Me dê uma receita de bolo")
    assert "veículos Leapmotor" in answer.text
    assert "bolo" not in answer.text
    assert not answer.source_ids and not answer.handoff_required
    assert agent.sessions[("local", "synthetic-scope")]["usage"]["calls"] == 0


async def test_wireless_ev_charging_does_not_substitute_quick_dc_charging():
    agent = make_agent()
    await agent.turn("synthetic-charging", "C10 BEV")
    answer = await agent.turn(
        "synthetic-charging", "Tem recarga sem fio para a bateria do carro?"
    )
    assert "rápida DC" not in answer.text
    assert "Não tenho confirmação desse recurso para essa versão." in answer.text
    assert "Você teria onde carregar" not in answer.text
    assert not answer.source_ids


async def test_colloquial_price_question_returns_approved_model_starting_price():
    agent = make_agent()
    await agent.turn("synthetic-price", "B10 BEV")
    answer = await agent.turn("synthetic-price", "quanto tá?")
    assert "R$ 182.990,00" in answer.text and "confirmação na loja" in answer.text
    assert answer.source_ids == ["src-leapmotor-starting-prices-v2"]
    assert not answer.handoff_required
