#include "GridCoreGameMode.h"

#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "GridCoreAvatar.h"
#include "GridCoreEnvironment.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "SGridCoreHUD.h"
#include "TimerManager.h"

AGridCoreGameMode::AGridCoreGameMode()
{
	PrimaryActorTick.bCanEverTick = true;
	DefaultPawnClass = nullptr;
	PlayerControllerClass = APlayerController::StaticClass();
	HUDClass = nullptr;
	ThreadId = TEXT("unreal-") + FGuid::NewGuid().ToString(EGuidFormats::DigitsWithHyphens);
}

void AGridCoreGameMode::StartPlay()
{
	Super::StartPlay();

	UWorld* World = GetWorld();
	if (!World)
	{
		return;
	}

	FActorSpawnParameters SpawnParams;
	SpawnParams.SpawnCollisionHandlingOverride = ESpawnActorCollisionHandlingMethod::AlwaysSpawn;

	EnvironmentActor = World->SpawnActor<AGridCoreEnvironment>(
		FVector::ZeroVector, FRotator::ZeroRotator, SpawnParams);
	AvatarActor = World->SpawnActor<AGridCoreAvatar>(
		FVector::ZeroVector, FRotator::ZeroRotator, SpawnParams);
	CameraActor = World->SpawnActor<ACameraActor>(
		FVector(0.0f, -840.0f, 325.0f), FRotator(-6.0f, 90.0f, 0.0f), SpawnParams);
	if (CameraActor)
	{
		if (UCameraComponent* Camera = CameraActor->GetCameraComponent())
		{
			Camera->SetFieldOfView(54.0f);
		}
	}

	SAssignNew(HudWidget, SGridCoreHUD).GameMode(this);
	if (GEngine && GEngine->GameViewport && HudWidget.IsValid())
	{
		GEngine->GameViewport->AddViewportWidgetContent(HudWidget.ToSharedRef(), 10);
	}

	if (APlayerController* PC = World->GetFirstPlayerController())
	{
		if (CameraActor)
		{
			PC->SetViewTargetWithBlend(CameraActor, 0.0f);
		}
		FInputModeGameAndUI InputMode;
		InputMode.SetLockMouseToViewportBehavior(EMouseLockMode::DoNotLock);
		InputMode.SetHideCursorDuringCapture(false);
		if (HudWidget.IsValid())
		{
			InputMode.SetWidgetToFocus(HudWidget);
		}
		PC->SetInputMode(InputMode);
		PC->bShowMouseCursor = true;
	}

	if (AvatarActor)
	{
		AvatarActor->SetMood(Mood);
	}

	ChatLog = TEXT("GRID CORE // UNREAL COMPANION\nConnect to your local GRID host to begin. The local run/api_token is auto-loaded when present.\n");
	UpdateHud();

	World->GetTimerManager().SetTimer(
		HealthTimerHandle,
		FTimerDelegate::CreateUObject(this, &AGridCoreGameMode::PollHealth),
		5.0f,
		true);

	const FString LocalToken = ReadLocalToken();
	if (!LocalToken.IsEmpty())
	{
		ConnectToHost(HostUrl, LocalToken);
	}
}

void AGridCoreGameMode::EndPlay(const EEndPlayReason::Type EndPlayReason)
{
	if (UWorld* World = GetWorld())
	{
		World->GetTimerManager().ClearTimer(HealthTimerHandle);
	}
	if (GEngine && GEngine->GameViewport && HudWidget.IsValid())
	{
		GEngine->GameViewport->RemoveViewportWidgetContent(HudWidget.ToSharedRef());
	}
	HudWidget.Reset();
	Super::EndPlay(EndPlayReason);
}

void AGridCoreGameMode::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	SceneTime += DeltaSeconds;

	if (CameraActor)
	{
		const float Angle = -HALF_PI + FMath::Sin(SceneTime * 0.12f) * 0.09f;
		const float Radius = 835.0f;
		const FVector Location(
			FMath::Cos(Angle) * Radius,
			FMath::Sin(Angle) * Radius,
			315.0f + FMath::Sin(SceneTime * 0.19f) * 12.0f);
		const FVector Target(0.0f, 0.0f, 162.0f);
		CameraActor->SetActorLocationAndRotation(Location, (Target - Location).Rotation());
	}
}

FString AGridCoreGameMode::ReadLocalToken() const
{
	const FString ProjectDir = FPaths::ConvertRelativePathToFull(FPaths::ProjectDir());
	const TArray<FString> Candidates = {
		FPaths::Combine(ProjectDir, TEXT("../../run/api_token")),
		FPaths::Combine(ProjectDir, TEXT("../../../run/api_token")),
	};
	for (const FString& Candidate : Candidates)
	{
		FString Content;
		if (FFileHelper::LoadFileToString(Content, *FPaths::ConvertRelativePathToFull(Candidate)))
		{
			Content.TrimStartAndEndInline();
			if (Content.Len() >= 12)
			{
				return Content;
			}
		}
	}
	return FString();
}

void AGridCoreGameMode::ConnectToHost(const FString& InUrl, const FString& InCredential)
{
	HostUrl = FGridCoreApi::NormalizeHost(InUrl);
	FString Credential = InCredential.TrimStartAndEnd();
	if (Credential.IsEmpty())
	{
		Credential = ReadLocalToken();
	}
	ErrorSummary.Empty();
	if (Credential.IsEmpty())
	{
		ErrorSummary = TEXT("Enter a pairing code or API token (or start GRID so run/api_token exists).");
		UpdateHud();
		return;
	}

	ErrorSummary = TEXT("Connecting to GRID...");
	UpdateHud();

	TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
	const FString HostCopy = HostUrl;
	FGridCoreApi::CheckHealth(HostCopy, Credential, [WeakThis, Credential, HostCopy](const FGridCoreHealth& Health)
	{
		AGridCoreGameMode* Self = WeakThis.Get();
		if (!Self)
		{
			return;
		}
		if (Health.bOk)
		{
			Self->OnConnected(Credential, Health);
			return;
		}
		if (!Health.Error.Contains(TEXT("Unauthorized")))
		{
			Self->bConnected = false;
			Self->ConnectionSummary = TEXT("HOST // OFFLINE");
			Self->ErrorSummary = Health.Error;
			Self->UpdateHud();
			return;
		}
		// The credential may be a pairing code instead of an API token.
		TWeakObjectPtr<AGridCoreGameMode> InnerWeak = WeakThis;
		FGridCoreApi::PairWithCode(HostCopy, Credential, [InnerWeak, HostCopy](bool bPairOk, const FString& NewToken, const FString& PairError)
		{
			AGridCoreGameMode* Inner = InnerWeak.Get();
			if (!Inner)
			{
				return;
			}
			if (!bPairOk)
			{
				Inner->ErrorSummary = PairError;
				Inner->UpdateHud();
				return;
			}
			TWeakObjectPtr<AGridCoreGameMode> FinalWeak = InnerWeak;
			FGridCoreApi::CheckHealth(HostCopy, NewToken, [FinalWeak, NewToken](const FGridCoreHealth& Health2)
			{
				AGridCoreGameMode* Final = FinalWeak.Get();
				if (!Final)
				{
					return;
				}
				if (Health2.bOk)
				{
					Final->OnConnected(NewToken, Health2);
				}
				else
				{
					Final->ErrorSummary = Health2.Error;
					Final->UpdateHud();
				}
			});
		});
	});
}

void AGridCoreGameMode::OnConnected(const FString& InToken, const FGridCoreHealth& Health)
{
	Token = InToken;
	bConnected = true;
	ErrorSummary.Empty();
	const FString Model = Health.Model.IsEmpty() ? TEXT("unknown model") : Health.Model;
	const FString Backend = Health.Backend.IsEmpty() ? TEXT("local") : Health.Backend;
	ConnectionSummary = FString::Printf(TEXT("HOST // ONLINE  //  %s  //  %s"), *Model, *Backend);
	AppendChat(FString::Printf(TEXT("[system] Connected to GRID (%s / %s)."), *Model, *Backend));
	SetMood(EGridCoreMood::Idle);
	RequestPairCode();
}

void AGridCoreGameMode::PollHealth()
{
	if (Token.IsEmpty())
	{
		return;
	}
	const FString HostCopy = HostUrl;
	const FString TokenCopy = Token;
	TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
	FGridCoreApi::CheckHealth(HostCopy, TokenCopy, [WeakThis](const FGridCoreHealth& Health)
	{
		AGridCoreGameMode* Self = WeakThis.Get();
		if (!Self)
		{
			return;
		}
		if (Health.bOk)
		{
			const bool bWasOffline = !Self->bConnected;
			Self->bConnected = true;
			const FString Model = Health.Model.IsEmpty() ? TEXT("unknown model") : Health.Model;
			const FString Backend = Health.Backend.IsEmpty() ? TEXT("local") : Health.Backend;
			Self->ConnectionSummary = FString::Printf(TEXT("HOST // ONLINE  //  %s  //  %s"), *Model, *Backend);
			if (bWasOffline)
			{
				Self->ErrorSummary.Empty();
				Self->AppendChat(TEXT("[system] GRID host link restored."));
			}
		}
		else
		{
			Self->bConnected = false;
			Self->ConnectionSummary = TEXT("HOST // OFFLINE");
			Self->ErrorSummary = Health.Error;
		}
		Self->UpdateHud();
	});
}

void AGridCoreGameMode::RequestPairCode()
{
	if (Token.IsEmpty())
	{
		return;
	}
	const FString HostCopy = HostUrl;
	const FString TokenCopy = Token;
	TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
	FGridCoreApi::GetPairCode(HostCopy, TokenCopy, [WeakThis](const FString& Code)
	{
		AGridCoreGameMode* Self = WeakThis.Get();
		if (!Self || Code.IsEmpty())
		{
			return;
		}
		Self->WebPairCode = Code;
		if (Self->bDeckOpen && Self->HudWidget.IsValid())
		{
			Self->HudWidget->TryDeckLogin(Code);
		}
	});
}

void AGridCoreGameMode::AppendChat(const FString& Line)
{
	ChatLog += Line + TEXT("\n");
	if (ChatLog.Len() > 18000)
	{
		ChatLog = ChatLog.Right(13000);
	}
}

void AGridCoreGameMode::UpdateHud()
{
	if (!HudWidget.IsValid())
	{
		return;
	}
	HudWidget->SetConnectionStatus(ConnectionSummary, bConnected);
	HudWidget->SetCoreStatus(CoreSummary);
	HudWidget->SetChatLog(ChatLog);
	HudWidget->SetError(ErrorSummary);
	HudWidget->SetVoiceEnabled(bVoiceEnabled);
}

void AGridCoreGameMode::SetMood(EGridCoreMood NewMood)
{
	Mood = NewMood;
	switch (Mood)
	{
	case EGridCoreMood::Thinking:
		CoreSummary = TEXT("CORE // THINKING");
		break;
	case EGridCoreMood::Speaking:
		CoreSummary = TEXT("CORE // SPEAKING");
		break;
	case EGridCoreMood::Error:
		CoreSummary = TEXT("CORE // ERROR");
		break;
	default:
		CoreSummary = TEXT("CORE // IDLE");
		break;
	}
	if (AvatarActor)
	{
		AvatarActor->SetMood(NewMood);
	}
	UpdateHud();
}

void AGridCoreGameMode::SendPromptFromHud(const FString& RawText)
{
	const FString Prompt = RawText.TrimStartAndEnd();
	if (Prompt.IsEmpty())
	{
		return;
	}
	if (!bConnected || Token.IsEmpty())
	{
		ErrorSummary = TEXT("Connect to the GRID host first (top-right panel).");
		UpdateHud();
		return;
	}
	if (bBusy)
	{
		ErrorSummary = TEXT("GRID is still working on the previous directive.");
		UpdateHud();
		return;
	}

	ErrorSummary.Empty();
	AppendChat(FString::Printf(TEXT("YOU // %s"), *Prompt));
	UpdateHud();

	if (Prompt.StartsWith(TEXT("/")))
	{
		bBusy = true;
		SetMood(EGridCoreMood::Thinking);
		const FString HostCopy = HostUrl;
		const FString TokenCopy = Token;
		TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
		FGridCoreApi::RunCommand(HostCopy, TokenCopy, Prompt, [WeakThis](bool bOk, const FString& Output, const FString& Error)
		{
			AGridCoreGameMode* Self = WeakThis.Get();
			if (!Self)
			{
				return;
			}
			Self->bBusy = false;
			if (!bOk)
			{
				Self->ErrorSummary = Error;
				Self->AppendChat(FString::Printf(TEXT("GRID // [error] %s"), *Error));
				Self->SetMood(EGridCoreMood::Error);
				return;
			}
			Self->AppendChat(FString::Printf(TEXT("GRID // %s"), *Output));
			Self->SetMood(EGridCoreMood::Idle);
		});
		return;
	}

	DoSendPrompt(Prompt);
}

void AGridCoreGameMode::DoSendPrompt(const FString& Prompt)
{
	bBusy = true;
	++RunCounter;
	const FString RunId = FString::Printf(
		TEXT("run-%d-%s"),
		RunCounter,
		*FGuid::NewGuid().ToString(EGuidFormats::DigitsWithHyphens));
	SetMood(EGridCoreMood::Thinking);

	const FString HostCopy = HostUrl;
	const FString TokenCopy = Token;
	const FString ThreadCopy = ThreadId;
	TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
	FGridCoreApi::SendPrompt(HostCopy, TokenCopy, ThreadCopy, RunId, Prompt, [WeakThis](bool bOk, const FString& Text, const FString& Error)
	{
		AGridCoreGameMode* Self = WeakThis.Get();
		if (!Self)
		{
			return;
		}
		Self->bBusy = false;
		if (!bOk)
		{
			Self->ErrorSummary = Error;
			Self->AppendChat(FString::Printf(TEXT("GRID // [error] %s"), *Error));
			Self->SetMood(EGridCoreMood::Error);
			return;
		}
		Self->ErrorSummary.Empty();
		Self->AppendChat(FString::Printf(TEXT("GRID // %s"), *Text));
		if (Self->bVoiceEnabled)
		{
			Self->SetMood(EGridCoreMood::Speaking);
			Self->SpeakReply(Text);
		}
		else
		{
			Self->SetMood(EGridCoreMood::Idle);
		}
	});
}

FString AGridCoreGameMode::CleanForSpeech(const FString& Text)
{
	FString Clean = Text;
	while (true)
	{
		const int32 Start = Clean.Find(TEXT("```"));
		if (Start == INDEX_NONE)
		{
			break;
		}
		const int32 End = Clean.Find(TEXT("```"), ESearchCase::CaseSensitive, ESearchDir::FromStart, Start + 3);
		if (End == INDEX_NONE)
		{
			Clean.LeftInline(Start);
			break;
		}
		Clean.RemoveAt(Start, End + 3 - Start);
	}

	FString Result;
	Result.Reserve(FMath::Min(Clean.Len(), 1600));
	for (const TCHAR Character : Clean)
	{
		TCHAR Out = Character;
		if (Out == TEXT('\n') || Out == TEXT('\r') || Out == TEXT('\t'))
		{
			Out = TEXT(' ');
		}
		else if (Out == TEXT('*') || Out == TEXT('_') || Out == TEXT('#') || Out == TEXT('>') || Out == TEXT('`') || Out == TEXT('|') || Out == TEXT('~'))
		{
			Out = TEXT(' ');
		}
		if (Out == TEXT(' ') && Result.EndsWith(TEXT(" ")))
		{
			continue;
		}
		Result.AppendChar(Out);
	}
	Result.TrimStartAndEndInline();
	if (Result.Len() > 1600)
	{
		Result.LeftInline(1600);
	}
	return Result;
}

void AGridCoreGameMode::SpeakReply(const FString& ReplyText)
{
	const FString Speech = CleanForSpeech(ReplyText);
	if (Speech.IsEmpty())
	{
		SetMood(EGridCoreMood::Idle);
		return;
	}
	const FString HostCopy = HostUrl;
	const FString TokenCopy = Token;
	TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
	FGridCoreApi::RunCommand(
		HostCopy,
		TokenCopy,
		TEXT("/voice speak ") + Speech,
		[WeakThis](bool bOk, const FString& Output, const FString& Error)
		{
			AGridCoreGameMode* Self = WeakThis.Get();
			if (!Self)
			{
				return;
			}
			if (!bOk)
			{
				Self->ErrorSummary = FString::Printf(TEXT("Voice: %s"), *Error);
			}
			else if (Self->ErrorSummary.StartsWith(TEXT("Voice:")))
			{
				Self->ErrorSummary.Empty();
			}
			if (Self->Mood == EGridCoreMood::Speaking)
			{
				Self->SetMood(EGridCoreMood::Idle);
			}
			else
			{
				Self->UpdateHud();
			}
		});
}

void AGridCoreGameMode::ToggleVoice()
{
	bVoiceEnabled = !bVoiceEnabled;
	if (!bVoiceEnabled && bConnected && !Token.IsEmpty())
	{
		TWeakObjectPtr<AGridCoreGameMode> WeakThis(this);
		FGridCoreApi::RunCommand(HostUrl, Token, TEXT("/voice stop"), [WeakThis](bool, const FString&, const FString&) {});
	}
	if (Mood == EGridCoreMood::Speaking && !bVoiceEnabled)
	{
		SetMood(EGridCoreMood::Idle);
	}
	else
	{
		UpdateHud();
	}
}

void AGridCoreGameMode::ToggleDeck()
{
	bDeckOpen = !bDeckOpen;
	if (HudWidget.IsValid())
	{
		HudWidget->SetDeckVisible(bDeckOpen);
	}
	if (bDeckOpen)
	{
		RequestPairCode();
	}
	UpdateHud();
}
