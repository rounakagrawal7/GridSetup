#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "GridCoreApi.h"
#include "GridCoreTypes.h"
#include "GridCoreGameMode.generated.h"

class ACameraActor;
class AGridCoreAvatar;
class AGridCoreEnvironment;
class SGridCoreHUD;

enum class EGridCoreMoveKey : uint8
{
	Forward,
	Back,
	Left,
	Right,
	Boost
};

UCLASS()
class GRIDCORE_API AGridCoreGameMode : public AGameModeBase
{
	GENERATED_BODY()

public:
	AGridCoreGameMode();

	virtual void StartPlay() override;
	virtual void EndPlay(const EEndPlayReason::Type EndPlayReason) override;
	virtual void Tick(float DeltaSeconds) override;

	void ConnectToHost(const FString& InUrl, const FString& InCredential);
	void SendPromptFromHud(const FString& RawText);
	void ToggleVoice();
	void ToggleDeck();
	void RequestPairCode();

	// Open-world free-roam controls (driven by the Slate HUD).
	void SetMoveKey(EGridCoreMoveKey Key, bool bPressed);
	void AddLookInput(float DeltaYawDeg, float DeltaPitchDeg);
	void AdjustAltitude(float DeltaMeters);
	void ToggleCinematic();
	void RecallToCore();

	FString GetHostUrl() const { return HostUrl; }
	FString GetWebLoginCode() const { return WebPairCode; }
	bool IsDeckOpen() const { return bDeckOpen; }
	bool IsVoiceEnabled() const { return bVoiceEnabled; }
	bool IsConnected() const { return bConnected; }
	bool IsCinematicMode() const { return bCinematic; }
	FVector2D GetPlayerPosMeters() const { return PlayerPosMeters; }
	float GetViewYaw() const { return ViewYaw; }

private:
	void OnConnected(const FString& InToken, const FGridCoreHealth& Health);
	void PollHealth();
	void AppendChat(const FString& Line);
	void UpdateHud();
	void SetMood(EGridCoreMood NewMood);
	void DoSendPrompt(const FString& Prompt);
	void SpeakReply(const FString& ReplyText);
	void UpdateCamera(float DeltaSeconds);
	void RefreshNavInfo();
	FString ReadLocalToken() const;
	static FString CleanForSpeech(const FString& Text);

	UPROPERTY(Transient)
	TObjectPtr<AGridCoreEnvironment> EnvironmentActor;

	UPROPERTY(Transient)
	TObjectPtr<AGridCoreAvatar> AvatarActor;

	UPROPERTY(Transient)
	TObjectPtr<ACameraActor> CameraActor;

	TSharedPtr<SGridCoreHUD> HudWidget;

	FString HostUrl = TEXT("http://127.0.0.1:8771");
	FString Token;
	FString WebPairCode;
	FString ChatLog;
	FString ConnectionSummary = TEXT("HOST // OFFLINE");
	FString CoreSummary = TEXT("CORE // IDLE");
	FString ErrorSummary;
	FString ThreadId;
	int32 RunCounter = 0;
	bool bConnected = false;
	bool bBusy = false;
	bool bVoiceEnabled = true;
	bool bDeckOpen = false;
	EGridCoreMood Mood = EGridCoreMood::Idle;
	FTimerHandle HealthTimerHandle;
	float SceneTime = 0.0f;

	// Free-roam camera state (world positions in meters).
	FVector2D PlayerPosMeters = FVector2D(0.0f, -14.5f);
	float ViewYaw = 90.0f;
	float ViewPitch = -1.5f;
	float HoverHeight = 2.8f;
	float MoveSpeed = 16.0f;
	bool bMoveForward = false;
	bool bMoveBack = false;
	bool bMoveLeft = false;
	bool bMoveRight = false;
	bool bBoost = false;
	bool bCinematic = false;
	bool bCamInitialized = false;
	FVector CurrentCamPosMeters = FVector::ZeroVector;
	FRotator CurrentCamRot = FRotator::ZeroRotator;
	float NavTimer = 0.0f;
};
