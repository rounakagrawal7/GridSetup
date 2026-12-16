#include "GridCoreGameMode.h"

#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "GridCoreAvatar.h"
#include "HAL/IConsoleManager.h"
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

	// The project runs with auto-exposure disabled; a fixed EV offset gives the outdoor sector
	// a dusk exposure where neon emissives read clearly without washing out the terrain.
	if (IConsoleVariable* ExposureOffset = IConsoleManager::Get().FindConsoleVariable(TEXT("r.ExposureOffset")))
	{
		ExposureOffset->Set(-1.9f, ECVF_SetByGameSetting);
	}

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
		FVector(0.0f, 0.0f, 118.0f), FRotator::ZeroRotator, SpawnParams);
	CameraActor = World->SpawnActor<ACameraActor>(
		FVector(0.0f, -2200.0f, 340.0f), FRotator(-3.0f, 90.0f, 0.0f), SpawnParams);
	if (CameraActor)
	{
		if (UCameraComponent* Camera = CameraActor->GetCameraComponent())
		{
			Camera->SetFieldOfView(92.0f);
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
	if (EnvironmentActor)
	{
		EnvironmentActor->SetCoreMood(Mood);
	}

	ChatLog = TEXT("GRID CORE // NEON FRONTIER\nWASD move // hold RMB to look // Shift boost // Wheel altitude // V cinematic // R recall\nConnect to your local GRID host to begin. The local run/api_token is auto-loaded when present.\n");
	UpdateHud();

	UpdateCamera(0.0f);
	RefreshNavInfo();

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

	UpdateCamera(DeltaSeconds);

	NavTimer += DeltaSeconds;
	if (NavTimer >= 0.12f)
	{
		NavTimer = 0.0f;
		RefreshNavInfo();
	}
}

void AGridCoreGameMode::UpdateCamera(float DeltaSeconds)
{
	FVector TargetLocMeters = FVector::ZeroVector;
	FRotator TargetRot = FRotator::ZeroRotator;
	const float WorldRadius = AGridCoreEnvironment::WorldRadiusMeters();

	if (bCinematic)
	{
		const float Angle = -HALF_PI + FMath::Sin(SceneTime * 0.12f) * 0.85f;
		const float Radius = 22.0f;
		const float X = FMath::Cos(Angle) * Radius;
		const float Y = FMath::Sin(Angle) * Radius;
		const float Ground = AGridCoreEnvironment::TerrainHeightMeters(X, Y);
		const FVector Loc(X, Y, Ground + 6.2f + FMath::Sin(SceneTime * 0.2f) * 1.0f);
		const FVector LookAt(0.0f, 0.0f, 2.4f);
		TargetLocMeters = Loc;
		TargetRot = (LookAt - Loc).Rotation();
	}
	else
	{
		const float ForwardInput = (bMoveForward ? 1.0f : 0.0f) - (bMoveBack ? 1.0f : 0.0f);
		const float RightInput = (bMoveRight ? 1.0f : 0.0f) - (bMoveLeft ? 1.0f : 0.0f);
		if (ForwardInput != 0.0f || RightInput != 0.0f)
		{
			const float YawRad = FMath::DegreesToRadians(ViewYaw);
			const FVector2D Fwd(FMath::Cos(YawRad), FMath::Sin(YawRad));
			const FVector2D Right(-FMath::Sin(YawRad), FMath::Cos(YawRad));
			FVector2D Dir = Fwd * ForwardInput + Right * RightInput;
			if (!Dir.IsNearlyZero())
			{
				Dir.Normalize();
			}
			const float Speed = MoveSpeed * (bBoost ? 2.6f : 1.0f);
			PlayerPosMeters += Dir * Speed * DeltaSeconds;
		}
		if (PlayerPosMeters.Size() > WorldRadius)
		{
			PlayerPosMeters = PlayerPosMeters.GetSafeNormal() * WorldRadius;
		}
		const float Ground = AGridCoreEnvironment::TerrainHeightMeters(PlayerPosMeters.X, PlayerPosMeters.Y);
		const float Bob = FMath::Sin(SceneTime * 1.7f) * 0.05f;
		TargetLocMeters = FVector(PlayerPosMeters.X, PlayerPosMeters.Y, Ground + HoverHeight + Bob);
		TargetRot = FRotator(ViewPitch, ViewYaw, 0.0f);
	}

	if (!bCamInitialized)
	{
		CurrentCamPosMeters = TargetLocMeters;
		CurrentCamRot = TargetRot;
		bCamInitialized = true;
	}
	else
	{
		CurrentCamPosMeters = FMath::VInterpTo(CurrentCamPosMeters, TargetLocMeters, DeltaSeconds, bCinematic ? 2.5f : 12.0f);
		CurrentCamRot = FMath::RInterpTo(CurrentCamRot, TargetRot, DeltaSeconds, 12.0f);
	}

	if (CameraActor)
	{
		CameraActor->SetActorLocationAndRotation(CurrentCamPosMeters * 100.0f, CurrentCamRot);
	}
}

void AGridCoreGameMode::RefreshNavInfo()
{
	if (!HudWidget.IsValid())
	{
		return;
	}
	const FString Zone = AGridCoreEnvironment::ZoneAt(PlayerPosMeters);
	FString Subtitle = TEXT("UNCHARTED DUNES // SECTOR 07");
	for (const FGridCoreLandmark& Landmark : AGridCoreEnvironment::GetLandmarks())
	{
		if (Landmark.Name == Zone)
		{
			Subtitle = Landmark.Subtitle;
			break;
		}
	}
	const FString Mode = bCinematic ? TEXT("CINEMATIC ORBIT") : TEXT("FREE ROAM");
	const FString Coords = FString::Printf(
		TEXT("X %+.0f m   Y %+.0f m   ALT %.1f m   HDG %.0f"),
		PlayerPosMeters.X,
		PlayerPosMeters.Y,
		HoverHeight,
		FMath::Fmod(ViewYaw + 360.0f, 360.0f));
	HudWidget->SetNavInfo(Zone, Subtitle, Mode, Coords, bCinematic);
}

void AGridCoreGameMode::SetMoveKey(EGridCoreMoveKey Key, bool bPressed)
{
	switch (Key)
	{
	case EGridCoreMoveKey::Forward:
		bMoveForward = bPressed;
		break;
	case EGridCoreMoveKey::Back:
		bMoveBack = bPressed;
		break;
	case EGridCoreMoveKey::Left:
		bMoveLeft = bPressed;
		break;
	case EGridCoreMoveKey::Right:
		bMoveRight = bPressed;
		break;
	case EGridCoreMoveKey::Boost:
		bBoost = bPressed;
		break;
	default:
		break;
	}
}

void AGridCoreGameMode::AddLookInput(float DeltaYawDeg, float DeltaPitchDeg)
{
	if (bCinematic)
	{
		return;
	}
	ViewYaw = FMath::UnwindDegrees(ViewYaw + DeltaYawDeg);
	ViewPitch = FMath::Clamp(ViewPitch + DeltaPitchDeg, -70.0f, 55.0f);
}

void AGridCoreGameMode::AdjustAltitude(float DeltaMeters)
{
	if (bCinematic)
	{
		return;
	}
	HoverHeight = FMath::Clamp(HoverHeight + DeltaMeters, 2.2f, 52.0f);
}

void AGridCoreGameMode::ToggleCinematic()
{
	bCinematic = !bCinematic;
	RefreshNavInfo();
}

void AGridCoreGameMode::RecallToCore()
{
	PlayerPosMeters = FVector2D(0.0f, -14.5f);
	ViewYaw = 90.0f;
	ViewPitch = -1.5f;
	HoverHeight = 2.8f;
	bCinematic = false;
	bCamInitialized = false;
	UpdateCamera(0.0f);
	RefreshNavInfo();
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
	if (EnvironmentActor)
	{
		EnvironmentActor->SetCoreMood(NewMood);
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
